"""T11: DES-01 model, DES-05 mass/CG/inertia and overrides, DES-12 warnings, the design module."""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from rocketstudio.design import checks, massprops, model

RHO = 1000.0
MAT = {"name": "t", "type": "bulk", "density": RHO, "source": "test"}


def rocket(*body):
    return model.normalize_design({"rocket": {"type": "rocket", "name": "R", "children": [
        {"type": "stage", "name": "S", "children": list(body)}]}})


def tube(L=0.4, R=0.03, t=0.0015, **kw):
    return {"type": "body_tube", "name": kw.pop("name", "BT"), "length_m": L, "outer_radius_m": R, "thickness_m": t, "material": MAT, **kw}


def test_DES_01_normalize_defaults_and_errors():
    c = model.component("body_tube", "Airframe")
    assert c["length_m"] > 0 and c["overrides"]["mass_kg"] is None and c["children"] == []
    with pytest.raises(model.DesignError) as e:
        model.normalize({"type": "warp_drive"})
    assert e.value.code == "UNKNOWN_TYPE"
    with pytest.raises(model.DesignError) as e:
        model.normalize({"type": "body_tube", "name": "BT", "length_m": -1})
    assert e.value.code == "NEGATIVE" and e.value.field == "length_m"
    with pytest.raises(model.DesignError) as e:
        model.normalize({"type": "stage", "children": [{"type": "fins"}]})
    with pytest.raises(model.DesignError) as e:
        model.normalize({"type": "stage", "children": [{"type": "centering_ring"}]})
    assert e.value.code == "BAD_PARENT"
    with pytest.raises(model.DesignError):
        model.normalize({"type": "body_tube", "length_m": float("nan")})
    with pytest.raises(model.DesignError) as e:
        model.normalize({"type": "stage", "children": [{"type": "body_tube", "id": "a"}, {"type": "body_tube", "id": "a"}]})
    assert e.value.code == "DUPLICATE_ID"


def test_DES_05_tube_mass_cg_inertia_exact():
    r = massprops.compute(rocket(tube()))["structure"]
    v = math.pi * (0.03 ** 2 - 0.0285 ** 2) * 0.4
    m = RHO * v
    assert r["mass_kg"] == pytest.approx(m, rel=1e-12)
    assert r["cg_m"][0] == pytest.approx(0.2, rel=1e-12)
    assert r["ixx_roll"] == pytest.approx(m * (0.03 ** 2 + 0.0285 ** 2) / 2, rel=1e-12)
    assert r["iyy"] == pytest.approx(m * (3 * (0.03 ** 2 + 0.0285 ** 2) + 0.16) / 12, rel=1e-12)
    rp = r["rocketpy_inertia"]
    assert rp["I33"] == r["ixx_roll"] and rp["I11"] == rp["I22"] == r["iyy"]


def test_DES_01_positions_after_top_bottom_middle_absolute():
    nose = {"type": "nose_cone", "name": "N", "length_m": 0.1, "aft_radius_m": 0.03, "material": MAT}
    kids = [
        {"type": "mass_component", "name": "top", "mass_kg": 0.1, "packed_length_m": 0.02, "position": {"method": "top", "offset": 0.05}},
        {"type": "mass_component", "name": "bottom", "mass_kg": 0.1, "packed_length_m": 0.02, "position": {"method": "bottom", "offset": -0.01}},
        {"type": "mass_component", "name": "middle", "mass_kg": 0.1, "packed_length_m": 0.02, "position": {"method": "middle", "offset": 0.0}},
        {"type": "mass_component", "name": "abs", "mass_kg": 0.1, "packed_length_m": 0.02, "position": {"method": "absolute", "offset": 0.0}}]
    d = rocket(nose, tube(children=kids))
    rows = {r["name"]: r for r in massprops.compute(d)["components"]}
    assert rows["BT"]["x_front_m"] == pytest.approx(0.1)
    assert rows["top"]["own_cg_x_m"] == pytest.approx(0.1 + 0.05 + 0.01)
    assert rows["bottom"]["own_cg_x_m"] == pytest.approx(0.1 + 0.4 - 0.02 - 0.01 + 0.01)
    assert rows["middle"]["own_cg_x_m"] == pytest.approx(0.1 + 0.2)
    assert rows["abs"]["own_cg_x_m"] == pytest.approx(0.01)


def test_DES_01_auto_radii():
    d = rocket({"type": "nose_cone", "name": "N", "length_m": 0.1, "aft_radius_m": 0.0, "aft_radius_auto": True, "material": MAT},
               tube(children=[
                   {"type": "inner_tube", "name": "MMT", "length_m": 0.1, "outer_radius_m": 0.01, "thickness_m": 0.0005, "material": MAT,
                    "position": {"method": "bottom", "offset": 0.0}},
                   {"type": "centering_ring", "name": "CR", "length_m": 0.003, "material": MAT, "position": {"method": "bottom", "offset": -0.02}},
                   {"type": "centering_ring", "name": "CR far", "length_m": 0.003, "material": MAT, "position": {"method": "top", "offset": 0.0}}]),
               {"type": "transition", "name": "Boat", "length_m": 0.03, "fore_radius_auto": True, "aft_radius_m": 0.02, "material": MAT})
    massprops.resolve_auto(d["rocket"])
    flat = {c["name"]: c for c, _ in model.walk(d["rocket"])}
    assert flat["N"]["aft_radius_m"] == pytest.approx(0.03)
    assert flat["Boat"]["fore_radius_m"] == pytest.approx(0.03)
    assert flat["CR"]["outer_radius_m"] == pytest.approx(0.0285) and flat["CR"]["inner_radius_m"] == pytest.approx(0.01)
    assert flat["CR far"]["inner_radius_m"] == 0.0


def test_DES_01_fins_instances_and_inertia_symmetric():
    d = rocket(tube(children=[{"type": "trapezoid_fins", "name": "F", "fin_count": 4, "root_chord_m": 0.08, "tip_chord_m": 0.04,
                               "sweep_m": 0.03, "span_m": 0.06, "thickness_m": 0.003, "material": MAT}]))
    r = massprops.compute(d)
    I = np.array(r["structure"]["inertia_kgm2"])
    assert np.allclose(I, I.T) and np.all(np.linalg.eigvalsh(I) > 0)
    assert abs(r["structure"]["cg_m"][1]) < 1e-12 and abs(r["structure"]["cg_m"][2]) < 1e-12
    assert I[1, 1] == pytest.approx(I[2, 2], rel=1e-9)        # 4 fins: pitch = yaw
    row = next(x for x in r["components"] if x["type"] == "trapezoid_fins")
    assert row["instances"] == 4


def test_DES_01_clusters_pods_boosters():
    assert len(massprops.cluster_offsets("4-ring", 0.01, 1.0, 0.0)) == 4
    offs = massprops.cluster_offsets("3-ring", 0.01, 1.0, 0.0)
    dists = [math.dist(offs[i], offs[(i + 1) % 3]) for i in range(3)]
    assert dists == pytest.approx([0.02] * 3)
    pod = {"type": "pod_set", "name": "Pods", "instance_count": 2, "position": {"method": "bottom", "offset": 0.0},
           "children": [tube(L=0.2, R=0.01, t=0.001, name="Pod tube")]}
    d = rocket(tube(children=[pod]))
    r = massprops.compute(d)
    rows = {x["name"]: x for x in r["components"]}
    assert rows["Pod tube"]["instances"] == 2
    m_pod = RHO * math.pi * (0.01 ** 2 - 0.009 ** 2) * 0.2
    assert rows["Pod tube"]["own_mass_kg"] == pytest.approx(2 * m_pod)
    assert rows["Pod tube"]["own_cg_x_m"] == pytest.approx(0.4 - 0.2 + 0.1)
    I = np.array(r["structure"]["inertia_kgm2"])
    assert I[0, 0] > 2 * m_pod * (0.03 + 0.01) ** 2 * 0.99       # pods far from the axis


def test_DES_05_overrides():
    base = rocket(tube(children=[{"type": "mass_component", "name": "Av", "mass_kg": 0.05, "packed_length_m": 0.04,
                                  "position": {"method": "top", "offset": 0.1}}]))
    s0 = massprops.compute(copy.deepcopy(base))["structure"]
    own = RHO * math.pi * (0.03 ** 2 - 0.0285 ** 2) * 0.4
    d = copy.deepcopy(base)
    d["rocket"]["children"][0]["children"][0]["overrides"]["mass_kg"] = 0.2
    assert massprops.compute(d)["structure"]["mass_kg"] == pytest.approx(0.25)
    d["rocket"]["children"][0]["children"][0]["overrides"]["mass_subtree"] = True
    s = massprops.compute(d)["structure"]
    assert s["mass_kg"] == pytest.approx(0.2) and s["cg_m"][0] == pytest.approx(s0["cg_m"][0])
    d = copy.deepcopy(base)
    d["rocket"]["children"][0]["children"][0]["overrides"].update(cg_m=0.3, cg_subtree=True)
    assert massprops.compute(d)["structure"]["cg_m"][0] == pytest.approx(0.3)
    d = copy.deepcopy(base)
    d["rocket"]["children"][0]["children"][0]["children"][0]["overrides"]["cg_m"] = 0.0
    s = massprops.compute(d)["structure"]
    assert s["mass_kg"] * s["cg_m"][0] == pytest.approx(own * 0.2 + 0.05 * 0.1)


def test_DES_05_motors_at_the_mount_aft_end():
    mmt = {"type": "inner_tube", "name": "MMT", "id": "mmt", "length_m": 0.1, "outer_radius_m": 0.01, "thickness_m": 0.0005,
           "material": MAT, "position": {"method": "bottom", "offset": 0.0}, "motor_mount": {"overhang_m": 0.01}}
    d = rocket(tube(children=[mmt]))
    mot = {"mmt": {"launch_mass_kg": 0.1, "burnout_mass_kg": 0.04, "length_m": 0.07, "launch_cg_m": 0.035, "burnout_cg_m": 0.04}}
    r = massprops.compute(d, mot)
    s = r["structure"]
    front = 0.4 + 0.01 - 0.07
    exp = (s["mass_kg"] * s["cg_m"][0] + 0.1 * (front + 0.035)) / (s["mass_kg"] + 0.1)
    assert r["launch"]["mass_kg"] == pytest.approx(s["mass_kg"] + 0.1)
    assert r["launch"]["cg_m"][0] == pytest.approx(exp)
    assert r["burnout"]["mass_kg"] == pytest.approx(s["mass_kg"] + 0.04)


def test_DES_05_not_finite_refused():
    d = rocket(tube())
    d["rocket"]["children"][0]["children"][0]["material"]["density"] = float("inf")
    with pytest.raises(model.DesignError):
        massprops.compute(d)


def test_DES_12_clean_design_and_named_warnings():
    clean = rocket({"type": "nose_cone", "name": "Nose", "length_m": 0.1, "aft_radius_m": 0.03, "thickness_m": 0.002, "material": MAT},
                   tube(name="Airframe", children=[
                       {"type": "inner_tube", "name": "MMT", "length_m": 0.1, "outer_radius_m": 0.01, "thickness_m": 0.0005,
                        "material": MAT, "position": {"method": "bottom", "offset": 0.0}},
                       {"type": "trapezoid_fins", "name": "Fins", "fin_count": 3, "root_chord_m": 0.06, "tip_chord_m": 0.03,
                        "sweep_m": 0.02, "span_m": 0.04, "thickness_m": 0.002, "material": MAT}]))
    assert checks.check(copy.deepcopy(clean)) == []
    bad = copy.deepcopy(clean)
    bt = bad["rocket"]["children"][0]["children"][1]
    bt["outer_radius_m"] = 0.035
    bt["children"][0]["outer_radius_m"] = 0.05
    bt["children"][1]["position"]["offset"] = 0.02
    w = {x["code"]: x for x in checks.check(bad)}
    assert {"RADIUS_STEP", "INNER_TOO_WIDE", "FINS_PAST_END"} <= set(w)
    assert w["RADIUS_STEP"]["names"] == ["Nose", "Airframe"] and "'Nose'" in w["RADIUS_STEP"]["message"]
    assert "'MMT'" in w["INNER_TOO_WIDE"]["message"] and "'Airframe'" in w["INNER_TOO_WIDE"]["message"]
    assert checks._self_cross([[0, 0], [1, 1], [1, 0], [0, 1]]) and not checks._self_cross([[0, 0], [0, 1], [1, 1], [1, 0]])


def test_DES_05_design_module_solver():
    from rocketstudio.design import module
    out = module.solve(rocket(tube()), {}, {}, None)
    assert out.values["structure"]["mass_kg"] > 0 and out.values["length_m"] == pytest.approx(0.4)
    assert out.values["reference_diameter_m"] == pytest.approx(0.06)


def test_DES_05_inactive_stage_left_out():
    d = model.normalize_design({"rocket": {"type": "rocket", "name": "R", "children": [
        {"type": "stage", "name": "Upper", "children": [tube(name="U")]},
        {"type": "stage", "name": "Booster", "children": [tube(name="B")]}]}})
    assert massprops.stage_numbers(d["rocket"]) == {d["rocket"]["children"][0]["id"]: 0, d["rocket"]["children"][1]["id"]: 1}
    both = massprops.compute(copy.deepcopy(d))["structure"]["mass_kg"]
    upper = massprops.compute(copy.deepcopy(d), active_stages=[0])["structure"]
    assert upper["mass_kg"] == pytest.approx(both / 2) and upper["cg_m"][0] == pytest.approx(0.2)


def test_DES_01_mutual_auto_radii_keep_the_front_stored_value():
    # T11 round 3 (Dual parachute deployment): nose aft auto (stored 28.3 mm) + tube auto (stored 25 mm)
    d = rocket({"type": "nose_cone", "name": "N", "length_m": 0.28, "aft_radius_m": 0.028321, "aft_radius_auto": True, "material": MAT},
               tube(R=0.025, name="T1", outer_radius_auto=True),
               tube(R=0.03, name="T2", outer_radius_auto=True),
               {"type": "transition", "name": "Tr", "length_m": 0.05, "fore_radius_m": 0.01, "fore_radius_auto": True,
                "aft_radius_m": 0.0, "aft_radius_auto": True, "material": MAT},
               tube(R=0.02, name="T3"))
    massprops.resolve_auto(d["rocket"])
    f = {c["name"]: c for c, _ in model.walk(d["rocket"])}
    assert f["N"]["aft_radius_m"] == f["T1"]["outer_radius_m"] == f["T2"]["outer_radius_m"] == pytest.approx(0.028321)
    assert f["Tr"]["fore_radius_m"] == pytest.approx(0.028321) and f["Tr"]["aft_radius_m"] == pytest.approx(0.02)
    once = copy.deepcopy(d)
    massprops.resolve_auto(d["rocket"])
    assert d == once


def test_DES_01_auto_packed_radius_keeps_the_packed_volume():
    chute = {"type": "parachute", "name": "Chute", "packed_length_m": 0.11285771168170697, "packed_radius_m": 0.0240094,
             "packed_radius_auto": True, "position": {"method": "top", "offset": 0.0762}, "diameter_m": 1.0}
    d = rocket(tube(R=0.028321, t=0.0009906, children=[chute]))
    for _ in range(2):                                              # idempotent
        massprops.resolve_auto(d["rocket"])
        c = d["rocket"]["children"][0]["children"][0]["children"][0]
        assert c["packed_radius_m"] == pytest.approx(0.028321 - 0.0009906)
        assert c["packed_length_m"] * c["packed_radius_m"] ** 2 == pytest.approx(0.11285771168170697 * 0.0240094 ** 2)
    assert c["packed_length_m"] / 2 == pytest.approx(0.0435, abs=5e-4)     # OpenRocket 24.12's CG of this part
