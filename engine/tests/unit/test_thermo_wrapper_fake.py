"""PRP-01/02 wrapper logic against a fake CEA module (runs without NASA CEA installed).

The fake returns RP-1311 Example 8 values in CEA's native units (bar, kJ/kg, kg/kmol, m/s),
so these tests pin down station mapping, unit conversion, Isp/Cf arithmetic and the
arguments handed to CEA. The real solver is exercised in test_thermo_cea.py.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from rocketstudio.thermo import api

ROOT = Path(__file__).resolve().parents[3]
REF = json.loads((ROOT / "validation/cases/V-THERMO-01/reference.json").read_text(encoding="utf-8"))
ROWS = REF["tables"]["rocket_equilibrium"]["rows"]
COLS = [0, 1, 2]          # chamber, throat, pi/p = 10


def col(key, scale=1.0):
    return np.array([ROWS[key][c] * scale for c in COLS])


class FakeMixture:
    made = []

    def __init__(self, species, products_from_reactants=False, omit=(), ions=False):
        self.species = species
        FakeMixture.made.append({"products": products_from_reactants, "ions": ions,
                                 "species": list(species)})

    def of_ratio_to_weights(self, ow, fw, of):
        return (np.asarray(fw) + of * np.asarray(ow)) / (1.0 + of)

    def moles_to_weights(self, m):
        return np.asarray(m, dtype=float)

    def calc_property(self, prop, w, T):
        return -1026054.9353          # J/kg, Example 8 mixture enthalpy


class FakeSolution:
    def __init__(self, solver):
        self.num_pts = 3
        self.converged = True
        self.last_error = 0
        self.T = col("T_K")
        self.P = col("p_Pa", 1e-5)                       # bar
        self.density = col("rho_kg_m3")
        self.M = col("M_kg_mol", 1e3)                    # kg/kmol
        self.MW = col("M_kg_mol", 1e3)
        self.enthalpy = col("h_J_kg", 1e-3)              # kJ/kg
        self.entropy = col("s_J_kgK", 1e-3)
        self.gamma_s = col("gamma_s")
        self.cp_eq = col("cp_J_kgK", 1e-3)
        self.cp_fr = col("cp_J_kgK", 0.5e-3)
        self.cv_eq = col("cp_J_kgK", 0.8e-3)
        self.cv_fr = col("cp_J_kgK", 0.4e-3)
        self.viscosity = np.array([1.0, 0.9, 0.8])        # millipoise
        self.conductivity_eq = np.array([1.0, 1.0, 1.0])
        self.conductivity_fr = np.array([1.0, 1.0, 1.0])
        self.Pr_eq = np.array([0.5, 0.5, 0.5])
        self.Pr_fr = np.array([0.7, 0.7, 0.7])
        self.Mach = col("mach")
        self.sonic_velocity = col("a_m_s")
        self.ae_at = np.array([0.0, 1.0, ROWS["eps"][2]])
        self.c_star = np.array([0.0] + [ROWS["cstar_m_s"][1]] * 2)
        self.Isp = np.array([0.0, ROWS["c_e_m_s"][1], ROWS["c_e_m_s"][2]])
        self.Isp_vacuum = np.array([0.0, ROWS["c_vac_m_s"][1], ROWS["c_vac_m_s"][2]])
        self.mole_fractions = {"H2O": np.array([0.6, 0.62, 0.65]), "H2": np.array([0.3, 0.3, 0.3]),
                               "O3": np.array([0.0, 0.0, 0.0])}
        self.mass_fractions = {}


class FakeSolver:
    calls = []

    def __init__(self, prod, reactants=None, transport=False, ions=False, insert=()):
        self.kw = {"transport": transport, "ions": ions, "insert": list(insert)}

    perturb_frozen = 1.0        # >1 makes the frozen pass return a different chamber T

    def solve(self, soln, w, pc, **kw):
        FakeSolver.calls.append({"w": np.array(w), "pc_bar": pc, **kw})
        soln.T = col("T_K") * (FakeSolver.perturb_frozen if "n_frz" in kw else 1.0)
        soln.ae_at = np.array([0.0, 1.0, kw["supar"][0] if "supar" in kw else ROWS["eps"][2]])


class FakeCea:
    __version__ = "3.3.4"
    R = 8314.51
    ENTHALPY, TP, HP = 4, 0, 1
    Mixture = FakeMixture
    RocketSolver = FakeSolver
    RocketSolution = FakeSolution

    @staticmethod
    def lib_version():
        return "3.3.4"

    class Reactant:
        def __init__(self, name, **kw):
            self.name = name

        def get_valid_temperature_range(self):
            return (90.17, 90.17) if self.name == "O2(L)" else (20.27, 20.27)


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setattr(api, "_CEA", FakeCea)
    api.clear_cache()
    FakeSolver.calls.clear()
    yield
    api.clear_cache()


PROP = {"fuel": [["H2(L)", 1.0, 20.27]], "oxidizer": [["O2(L)", 1.0, 90.17]]}
PROP_NAMES = ["H2(L)", "O2(L)"]


def test_PRP_02_station_mapping_and_units(fake):
    pc = 53.3172e5
    r = api.rocket(PROP, of=5.55157, pc=pc, pe=pc / 10.0, ambient_p=0.0)
    call = FakeSolver.calls[-1]
    assert call["pc_bar"] == pytest.approx(53.3172, rel=1e-12)
    assert call["pi_p"] == [pytest.approx(10.0, rel=1e-12)] and "supar" not in call
    assert call["iac"] is True and "n_frz" not in call
    assert call["hc"] == pytest.approx(-1026054.9353 / 8314.51, rel=1e-12)
    assert call["w"] == pytest.approx([1 / 6.55157, 5.55157 / 6.55157], rel=1e-12)
    for st, c in ((r.chamber, 0), (r.throat, 1), (r.exit, 2)):
        assert st.p == pytest.approx(ROWS["p_Pa"][c], rel=1e-12)
        assert st.T == ROWS["T_K"][c]
        assert st.M == pytest.approx(ROWS["M_kg_mol"][c], rel=1e-12)
        assert st.cp_eq == pytest.approx(ROWS["cp_J_kgK"][c], rel=1e-12)
        assert st.h == pytest.approx(ROWS["h_J_kg"][c], rel=1e-12)
        assert st.mu == pytest.approx([1.0, 0.9, 0.8][c] * 1e-4, rel=1e-12)
        assert st.k_eq == pytest.approx(st.mu * st.cp_eq / 0.5, rel=1e-12)
        assert st.k_fr == pytest.approx(st.mu * st.cp_fr / 0.7, rel=1e-12)
        assert not st.frozen and "O3" not in st.mole_fractions
    assert r.chamber.eps is None and r.throat.eps == 1.0
    assert r.eps == pytest.approx(ROWS["eps"][2], rel=1e-12)
    assert r.c_star == pytest.approx(ROWS["cstar_m_s"][2], rel=1e-12)
    assert r.Isp_vac == pytest.approx(ROWS["c_vac_m_s"][2] / 9.80665, rel=1e-12)
    assert r.Isp_amb == pytest.approx(r.Isp_vac, rel=1e-12)               # ambient_p = 0
    assert r.Cf_vac == pytest.approx(ROWS["c_vac_m_s"][2] / ROWS["cstar_m_s"][2], rel=1e-12)
    assert r.Tc == ROWS["T_K"][0] and r.pe == r.exit.p and r.Me == r.exit.mach
    assert r.source == "NASA CEA 3.3.4"


def test_PRP_02_ambient_isp_matched_expansion(fake):
    pc = 53.3172e5
    r = api.rocket(PROP, of=5.55157, pc=pc, pe=pc / 10.0, ambient_p=pc / 10.0)
    assert r.Isp_amb * 9.80665 == pytest.approx(ROWS["c_e_m_s"][2], rel=2e-6)


def test_PRP_02_frozen_models_set_n_frz(fake):
    pc = 53.3172e5
    r = api.rocket(PROP, 5.55157, pc, eps=20.0, model="frozen_throat")
    assert FakeSolver.calls[-1]["n_frz"] == 2 and FakeSolver.calls[-1]["supar"] == [20.0]
    assert [r.chamber.frozen, r.throat.frozen, r.exit.frozen] == [False, False, True]
    assert r.exit.cp == r.exit.cp_fr
    r = api.rocket(PROP, 5.55157, pc, eps=20.0, model="frozen_chamber")
    assert FakeSolver.calls[-1]["n_frz"] == 1
    assert [r.chamber.frozen, r.throat.frozen, r.exit.frozen] == [False, True, True]
    assert r.Cp == r.chamber.cp_fr and r.Pr == r.chamber.Pr_fr
    r_spec = 8314.51 / (r.chamber.M * 1000.0)
    assert r.gamma == pytest.approx(r.chamber.cp_fr / (r.chamber.cp_fr - r_spec), rel=1e-12)
    r = api.rocket(PROP, 5.55157, pc, eps=20.0, model="frozen_throat")
    assert r.gamma == r.chamber.gamma_s and r.Cp == r.chamber.cp_eq     # equilibrium to the throat


def test_PRP_02_input_errors(fake):
    with pytest.raises(api.ThermoError) as e:
        api.rocket(PROP, 5.5, 5e6)
    assert e.value.code == "EXIT_SPEC"
    with pytest.raises(api.ThermoError) as e:
        api.rocket(PROP, 5.5, 5e6, eps=0.5)
    assert e.value.code == "BAD_EPS" and e.value.as_dict()["field"] == "eps"
    with pytest.raises(api.ThermoError) as e:
        api.rocket(PROP, 5.5, 5e6, eps=10, model="bogus")
    assert e.value.code == "BAD_MODEL"
    with pytest.raises(api.ThermoError) as e:
        api.rocket({"fuel": [["PMMA", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]}, 2.0, 5e6, eps=10)
    assert e.value.code == "BAD_INGREDIENT"


def test_PRP_02_range_and_separation_warnings(fake):
    pc = 53.3172e5
    r = api.rocket(PROP, of=5.55157, pc=pc, pe=pc / 10.0, ambient_p=101325.0 * 20)
    assert any("Summerfield" in w for w in r.warnings)
    r = api.rocket(PROP, of=25.0, pc=40e6, eps=300.0)
    text = " ".join(r.warnings)
    assert "O/F" in text and "chamber pressure" in text and "area ratio" in text


def test_PRP_02_ions_set_on_reactants_and_products(fake):
    """CEA aborts the process if reactant and product element lists differ (electrons)."""
    FakeMixture.made.clear()
    api.rocket(PROP, 5.5, 53.3172e5, eps=10.0, ions=True)
    assert [m["ions"] for m in FakeMixture.made] == [True, True]


def test_PRP_02_frozen_two_pass_restricts_products(fake):
    """Frozen models: shifting pass first, then frozen with only the species present."""
    FakeMixture.made.clear()
    FakeSolver.calls.clear()
    r = api.rocket(PROP, 5.55157, 53.3172e5, eps=20.0, model="frozen_chamber")
    assert [("n_frz" in c, c.get("n_frz")) for c in FakeSolver.calls] == [(False, None), (True, 1)]
    only_mix = [m for m in FakeMixture.made if not m["products"] and m["species"] != PROP_NAMES]
    assert only_mix and sorted(only_mix[-1]["species"]) == ["H2", "H2O"]      # O3 is 0, dropped
    assert any("frozen pass used" in w for w in r.warnings)
    api.rocket(PROP, 5.55157, 53.3172e5, eps=20.0, model="shifting")
    assert "n_frz" not in FakeSolver.calls[-1]


def test_PRP_02_frozen_guard_rejects_changed_chamber(fake, monkeypatch):
    """T1 KNSB lesson: a frozen pass that changes the chamber state must not return numbers."""
    monkeypatch.setattr(FakeSolver, "perturb_frozen", 1.001)
    with pytest.raises(api.ThermoError) as e:
        api.rocket(PROP, 5.55157, 53.3172e5, eps=20.0, model="frozen_chamber")
    assert e.value.code == "FROZEN_CHAMBER_MISMATCH"


def test_PRP_02_solver_cache_reused(fake):
    pc = 53.3172e5
    api.rocket(PROP, 5.5, pc, eps=10.0)
    n = len(api._SOLVER_CACHE)
    api.rocket(PROP, 6.0, pc * 0.5, eps=20.0)
    assert len(api._SOLVER_CACHE) == n == 1
