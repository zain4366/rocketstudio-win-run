"""T22: loads (STR-01), fin flutter (STR-02), buckling and joints (STR-10), heating (AER-12): closed forms, the published worked
example (V-STR-01), the recovery-factor table (V-AERO-04) and the solver on a small rocket in both engines."""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from t15_helpers import flight_project, solve_flight, upstream
from rocketstudio.core import pipeline, schema, state
from rocketstudio.core.modules import Registry
from rocketstudio.structures import buckling, flutter, heating, loads, materials, module as sm

ROOT = Path(__file__).resolve().parents[3]
REG = Registry.default()


def _case(cid):
    return json.loads((ROOT / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- STR-01

def test_STR_01_uniform_body_closed_form():
    g = loads.Grid([], 1.0)
    m, s, a = loads.Distribution(g).add(2.0, (0, 1, 1, 1)), loads.Distribution(g).add(10.0, (0, 0, 0, 0)), loads.Distribution(g)
    r = loads.balance(g, m, s, a, 100.0, 1.0)
    x = r["x_m"]
    assert np.abs(r["shear_N"][1:-1] - 10 * (1 - 4 * x + 3 * x * x)[1:-1]).max() < 1e-9
    assert np.abs(r["moment_N_m"] - 10 * x * (1 - x) ** 2).max() < 1e-9
    assert r["max_moment_N_m"] == pytest.approx(40 / 27) and r["max_moment_x_m"] == pytest.approx(1 / 3)
    assert np.abs(r["axial_N"][:-1] - 100 * x[:-1]).max() < 1e-9


@pytest.mark.parametrize("cg", [0.1, 0.35, 0.5, 0.6, 0.95])
def test_STR_01_segment_keeps_amount_and_centre(cg):
    g = loads.Grid([0.0, 1.0], 1.0)
    d = loads.Distribution(g).add(3.0, loads.segment(0.0, 1.0, cg))
    x, q = d.all()
    assert q.sum() == pytest.approx(3.0) and (x * q).sum() / q.sum() == pytest.approx(cg, abs=2e-3) and (q >= 0).all()


@pytest.fixture(scope="module", params=["6dof", "3dof"])
def solved(request):
    p = flight_project()
    solve_flight(p, {"engine": request.param})
    p.modules["structures"] = schema.ModuleData(inputs={"materials": {"Cardboard, 0.689 g/cm3, bulk": {"E_Pa": 3e9, "tension_Pa": 2e7, "compression_Pa": 1e7}}})
    out = pipeline.solve(p, "structures", registry=REG)
    assert out[-1].status == "solved", out[-1].error
    return p, p.results["structures"].values


def test_STR_01_mass_and_lift_are_the_app_s_own():
    p = flight_project()
    up = upstream(p)
    d, mot = up["design"]["design"], up["design"]["motors"]["by_mount"]
    from rocketstudio.aero import barrowman as bm
    from rocketstudio.design import massprops as mp
    r, M = loads.Rocket(d, mot), mp.compute(d, mot)
    for f, k in ((0.0, "launch"), (1.0, "burnout")):
        x, w = r.mass(f).all()
        assert w.sum() == pytest.approx(M[k]["mass_kg"], rel=1e-9) and (x * w).sum() / w.sum() + r.x0 == pytest.approx(M[k]["cg_m"][0], rel=1e-9)
    a = math.radians(4)
    side, _ = r.side(1000.0, 0.3, a)
    x, q = side.all()
    an = bm.analyze(r.model, 0.3, a)
    assert q.sum() / (1000 * r.model.ref_area) == pytest.approx(an["cn"], rel=1e-4)
    assert (x * q).sum() / q.sum() == pytest.approx(an["cp_x_m"], rel=1e-3)


def test_STR_01_drag_sums_to_the_flight_s_with_an_override():
    p = flight_project()
    d = upstream(p)["design"]["design"]
    nose = d["rocket"]["children"][0]["children"][0]
    nose["overrides"] = {**nose["overrides"], "cd": 0.2}
    r = loads.Rocket(d, None)
    _, q = r.drag(50.0, 0.4).all()
    assert q.sum() == pytest.approx(50.0)


def test_STR_01_every_instant_is_in_balance(solved):
    _, v = solved
    assert len(v["instants"]) >= 20
    for i in v["instants"]:
        assert max(abs(i[k]) for k in ("shear_residual_rel", "moment_residual_rel", "axial_residual_rel")) <= 1e-6
    assert v["worst"]["max_moment_N_m"] == max(i["max_moment_N_m"] for i in v["instants"])
    assert {"Rail exit", "Max-Q", "Burnout"} <= {i["label"] for i in v["instants"]}


def test_STR_01_stresses_recompute(solved):
    _, v = solved
    for r in v["parts"]:
        ro, ri = r["outer_radius_m"], r["inner_radius_m"]
        A, I = math.pi * (ro ** 2 - ri ** 2), math.pi / 4 * (ro ** 4 - ri ** 4)
        b = abs(r["moment_N_m"]) * ro / I
        assert r["compression_Pa"] == pytest.approx(r["axial_N"] / A + b, rel=1e-9) and r["tension_Pa"] == pytest.approx(-r["axial_N"] / A + b, rel=1e-9)
    f = v["fins"][0]
    assert f["root_stress_Pa"] == pytest.approx(6 * f["force_N"] * f["arm_m"] / (f["root_chord_m"] * f["thickness_m"] ** 2))


def test_STR_01_unknown_material_gives_no_verdict(solved):
    _, v = solved
    card = [r for r in v["parts"] if r["material"].startswith("Cardboard")]
    assert card and all(r["margin"] is not None and r["verdict"] for r in card)
    assert v["fins"][0]["margin"] is None and "enter your own" in v["fins"][0]["message"]


def test_STR_10_joints_carry_the_diagram(solved):
    p, v = solved
    w = {round(x, 9): k for k, x in enumerate(v["worst"]["x_m"])}
    r = sm.instant({m: p.results[m].values for m in ("design", "motor_library", "aero", "environment", "flight")},
                   sm.StructuresInputs.model_validate(p.modules["structures"].inputs), v["worst"]["t_s"])
    assert r["instant"]["shear_N"] == pytest.approx(v["worst"]["shear_N"])
    for j in r["joints"]:
        k = w[round(j["x_m"], 9)]
        assert j["moment_N_m"] == pytest.approx(v["worst"]["bending_moment_N_m"][k]) and j["axial_N"] == pytest.approx(v["worst"]["axial_N"][k])
    assert r["joints"][0]["coupler"]["kind"] == "shoulder"


def test_module_registered_and_stale(solved):
    p, _ = solved
    assert state.status(p, "structures", REG) == "solved"
    old = p.modules["design"].inputs
    import copy
    new = copy.deepcopy(old)
    new["rocket"]["children"][0]["children"][0]["length_m"] *= 1.1
    p.modules["design"].inputs = new
    assert state.status(p, "structures", REG) == "stale"
    p.modules["design"].inputs = old
    assert state.status(p, "structures", REG) == "solved"


# ----------------------------------------------------------------------------- STR-02

def test_STR_02_worked_example():
    c = _case("V-STR-01")
    i, pr = c["inputs"], c["printed"]
    IN, PSI = 0.0254, 6894.757293168
    cx = flutter.centroid_x(i["root_chord_in"], i["tip_chord_in"], i["sweep_length_in"])
    assert cx == pytest.approx(pr["cx_in"], rel=0.01)
    eps = flutter.epsilon(cx, i["root_chord_in"])
    assert eps == pytest.approx(pr["epsilon"], rel=0.01)
    assert flutter.denominator_constant(0.25, 14.7) == pytest.approx(c["tn4197"]["eq18_constant_psi"], rel=0.001)
    for e in c["examples"]:
        v = flutter.speed(i["shear_modulus_psi"] * PSI, pr["speed_of_sound_ft_s"] * 0.3048, pr["pressure_psi"] * PSI, pr["aspect_ratio"], pr["taper_ratio"],
                          e["thickness_in"] / i["root_chord_in"], eps)
        assert v / 0.3048 == pytest.approx(e["flutter_ft_s"], rel=0.01)
    assert IN > 0


def test_STR_02_verdict_edges():
    assert [flutter.verdict(m) for m in (0.25, 0.2499, 0.20, 0.1999)] == ["pass", "warn", "warn", "fail"]


def test_STR_02_along_the_flight(solved):
    _, v = solved
    f = v["flutter"]["fins"][0]
    assert len(f["points"]) >= 50 and f["verdict"] == flutter.verdict(f["min_margin"])
    assert f["min_margin"] == pytest.approx(min(q["flutter_m_s"] / q["airspeed_m_s"] - 1 for q in f["points"] if q["airspeed_m_s"] > 0))


# ----------------------------------------------------------------------------- STR-10, AER-12, materials

def test_STR_10_shell_and_column():
    s = buckling.shell(0.05, 0.001, 70e9, 0.3)
    phi = math.sqrt(50) / 16
    assert s["gamma_axial"] == pytest.approx(1 - 0.901 * (1 - math.exp(-phi))) and s["gamma_bending"] > s["gamma_axial"]
    assert buckling.euler(70e9, 1e-8, 2.0) == pytest.approx(math.pi ** 2 * 700 / 4)
    assert buckling.interaction(-5, 10, 2, 10) == pytest.approx(0.2) and buckling.interaction(5, 10, -2, 10) == pytest.approx(0.7)


def test_STR_10_margin_from_the_ratio(solved):
    _, v = solved
    t = [r for r in v["buckling"]["tubes"] if r.get("ratio")]
    assert t
    for r in t:
        assert r["local_margin"] == pytest.approx(1 / (2.0 * r["ratio"]) - 1) and r["notes"]
        assert r["ratio"] == pytest.approx(buckling.interaction(r["axial_N"], r["axial_critical_N"], r["moment_N_m"], r["moment_critical_N_m"]))


@pytest.mark.parametrize("row", _case("V-AERO-04")["table"], ids=lambda r: f"Pr {r['prandtl']} N {r['N']}")
def test_AER_12_recovery_factor_table(row):
    for m, r in zip(_case("V-AERO-04")["mach"], row["r"]):
        assert heating.recovery_factor_turbulent(m, row["prandtl"], row["N"]) == pytest.approx(r, rel=0.015)


def test_AER_12_identities(solved):
    assert heating.total_temperature(1.0, 2.0) == pytest.approx(1.8)
    assert heating.recovery_factor_laminar(0.72) == pytest.approx(0.72 ** 0.5)
    _, v = solved
    h = v["heating"]
    assert "screening" in h["label"] and h["max_total_K"] >= h["max_recovery_K"]


def test_materials_every_value_has_a_source_and_own_values_win():
    src = materials.sources()
    for n in materials._index():
        m = materials.lookup(n)
        for p in materials.PROPERTIES:
            assert m[p] is None or (m[p]["value"] > 0 and m[p]["source"] in src)
    m = materials.lookup("Balsa", {"Balsa": {"G_Pa": 1e8}})
    assert m["G_Pa"]["value"] == 1e8 and m["G_Pa"]["source"] == "yours" and m["E_Pa"] is None
    assert not materials.lookup("Unobtainium")["listed"]


def test_without_a_flight_the_error_says_so():
    from rocketstudio.core.modules import ModuleError
    with pytest.raises(ModuleError) as e:
        sm.compute({"design": {}, "flight": {}}, sm.StructuresInputs())
    assert e.value.code == "NO_FLIGHT_RESULT"


# ----------------------------------------------------------------------------- above Mach 1 (FR-T12-01; ADR-022, finding closed)

def test_STR_01_fin_load_above_mach_1_agrees_with_linear_theory():
    """One fin's load without the body's effect against linear supersonic theory solved for its plan form (V-AERO-05's 10 % from Mach 2)."""
    import sys
    sys.path.insert(0, str(ROOT / "tools" / "t12"))
    import linear_fin_theory as lt
    r = loads.Rocket(upstream(flight_project())["design"]["design"], None)
    f, q, a = r.model.fins[0], 1000.0, math.radians(1.0)
    cr, ct = float(f.strips_c[0]), float(f.strips_c[-1])
    for mach in (2.0, 3.0):
        _, rows = r.side(q, mach, a)
        ours = q * r.model.ref_area * next(x for x in rows if x["id"] == f.id)["extra"]["cna_one_fin"] * a
        assert ours == pytest.approx(q * f.area * lt.fin_slope(cr, ct, f.span, float(f.strips_xle[-1] - f.strips_xle[0]), mach) * a, rel=0.10)
