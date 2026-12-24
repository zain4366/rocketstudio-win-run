"""PRP-01/02 unit conversions and ingredient library (run without NASA CEA installed)."""

import json
import math
from pathlib import Path

import pytest

from rocketstudio.thermo import ingredients, units

ROOT = Path(__file__).resolve().parents[3]


def test_PRP_01_unit_factors():
    assert units.bar_to_pa(1.0) == 1.0e5
    assert units.pa_to_bar(101325.0) == pytest.approx(1.01325, rel=1e-15)
    assert units.kj_to_j(2.5) == 2500.0
    assert units.mp_to_pa_s(1.0) == pytest.approx(1.0e-4, rel=1e-15)        # 1 P = 0.1 Pa s
    assert units.uw_cm_k_to_w_m_k(1.0e4) == pytest.approx(1.0, rel=1e-15)   # 1e-6 W / 1e-2 m
    assert units.kmol_to_mol_mass(18.015) == pytest.approx(0.018015, rel=1e-15)
    assert units.G0 == 9.80665
    assert units.isp_s_from_m_s(9.80665 * 300.0) == pytest.approx(300.0, rel=1e-15)


def test_PRP_05_every_ingredient_has_source_and_formula():
    doc = json.loads((ROOT / "data/propellants/ingredients.json").read_text(encoding="utf-8"))
    ids = set()
    for rec in doc["ingredients"]:
        assert rec["id"] not in ids
        ids.add(rec["id"])
        assert rec["source"].strip(), rec["id"]
        assert rec["formula"] and all(v > 0 for v in rec["formula"].values())
        assert rec["status"] in ("verified", "unresolved")
        for banned in ("recipe", "mixing", "casting", "procedure", "cure"):
            assert banned not in json.dumps(rec).lower(), f"PRP-07: {rec['id']} mentions {banned}"
    assert {"HTPB", "paraffin", "ABS", "PMMA", "sorbitol", "sucrose", "KNO3"} <= ids


def test_PRP_05_custom_reactant_conversion():
    lib = ingredients.library()
    htpb = ingredients.custom_from_record(lib["HTPB"])
    fw = 7.075 * 12.011 + 10.65 * 1.008 + 0.223 * 15.999 + 0.063 * 14.007
    assert htpb.h_kJ_per_mol == pytest.approx(-310.0 * fw / 1000.0, rel=1e-12)
    assert htpb.name == "RS-HTPB"
    sorb = ingredients.custom_from_record(lib["sorbitol"])
    assert sorb.h_kJ_per_mol == pytest.approx(-323.54 * 4.184, abs=0.01)
    kno3 = ingredients.custom_from_record(lib["KNO3"])
    assert kno3.h_kJ_per_mol == -494.0 and kno3.formula_dict == {"K": 1.0, "N": 1.0, "O": 3.0}


def test_PRP_05_unresolved_ingredient_refuses():
    lib = ingredients.library()
    with pytest.raises(ingredients.IngredientError, match="unresolved"):
        ingredients.custom_from_record(lib["PMMA"])


def test_PRP_05_temperature_must_match_stored():
    lib = ingredients.library()
    spec, T = ingredients.resolve("sorbitol", None, lib)
    assert T == 298.15 and isinstance(spec, ingredients.CustomReactant)
    with pytest.raises(ingredients.IngredientError, match="298.15"):
        ingredients.resolve("sorbitol", 350.0, lib)
    assert ingredients.resolve("O2(L)", 90.17, lib) == ("O2(L)", 90.17)


def test_PRP_05_inline_custom_reactant():
    rec = {"id": "X", "formula": {"C": 1, "H": 2}, "dHf_kJ_per_mol": -10.0, "T_K": 298.15,
           "source": "test"}
    spec, T = ingredients.resolve(rec, 298.15, {})
    assert spec.name == "RS-X" and spec.h_kJ_per_mol == -10.0 and T == 298.15
    with pytest.raises(ingredients.IngredientError, match="source"):
        ingredients.custom_from_record({**rec, "source": ""})


def test_PRP_02_isp_ambient_identity():
    """Isp_amb = (c_vac - pa * eps * c*/pc)/g0, and equals c_e/g0 when pa = pe.

    Uses RP-1311 Example 8 printed values (pi/p = 10 column): c_vac 3515.549 m/s,
    c_e 2967.386 m/s, eps 2.350276, c* 2332.336 m/s, pc 53.3172 bar, pe 5.33172 bar.
    """
    c_vac, c_e, eps, cstar, pc, pe = 3515.54944433854, 2967.38629798865, 2.35027559730687, \
        2332.33560769645, 53.3172e5, 5.33172e5
    c_amb = c_vac - pe * eps * cstar / pc
    assert c_amb == pytest.approx(c_e, rel=2e-6)
    assert math.isclose(units.isp_s_from_m_s(c_amb), c_e / 9.80665, rel_tol=2e-6)
