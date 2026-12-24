"""PRP-01/02/05 against the real NASA CEA package.

Skipped where `cea` is not installed (the cloud workspace), unless ROCKET_REQUIRE_CEA=1,
which tools/verify_T1.ps1 sets on the laptop so that a missing package fails loudly.
"""

import math
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

import importlib.util

# find_spec does not import cea, so rocketstudio.thermo performs the first import and loads
# CEA's data from the packaged folder (see api._cea).
HAVE_CEA = importlib.util.find_spec("cea") is not None

if not HAVE_CEA:
    if os.environ.get("ROCKET_REQUIRE_CEA") == "1":
        def test_cea_installed():
            pytest.fail("ROCKET_REQUIRE_CEA=1 but the 'cea' package is not importable")
    else:
        pytestmark = pytest.mark.skip(reason="NASA CEA ('cea') not installed here")

from rocketstudio import thermo  # noqa: E402

LOX_RP1 = {"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]}
KNSB = {"fuel": [["sorbitol", 1.0, 298.15]], "oxidizer": [["KNO3", 1.0, 298.15]]}


def _pin():
    for ln in (ROOT / "engine/requirements.txt").read_text(encoding="utf-8").splitlines():
        if ln.strip().lower().startswith("cea=="):
            return ln.split("==", 1)[1].strip()
    return None


def test_PRP_01_version_matches_pin_and_source_tag():
    assert thermo.cea_version() == _pin()
    assert thermo.source_tag().startswith(f"NASA CEA {_pin()}")


def test_PRP_01_data_loaded_from_package_not_cwd():
    d = thermo.cea_data_dir()
    assert d and Path(d).name == "data" and (Path(d) / "thermo.lib").is_file(), d


def test_PRP_02_lox_rp1_sane():
    r = thermo.rocket(LOX_RP1, 2.6, 7.0e6, eps=20.0)
    assert 3400 < r.Tc < 3900
    assert 0.020 < r.M < 0.026
    assert 1.1 < r.gamma < 1.3
    assert 1700 < r.c_star < 1900
    assert 320 < r.Isp_vac < 380
    assert r.throat.mach == pytest.approx(1.0, abs=1e-3)
    assert r.exit.mach > 3 and r.exit.eps == pytest.approx(20.0, rel=1e-6)
    assert r.Isp_amb < r.Isp_vac
    assert sum(r.chamber.mole_fractions.values()) == pytest.approx(1.0, abs=1e-6)
    assert 1e-5 < r.mu < 2e-4 and 0.05 < r.k < 5.0 and 0.3 < r.Pr < 1.2


def test_PRP_02_frozen_below_shifting():
    s = thermo.rocket(LOX_RP1, 2.6, 7.0e6, eps=20.0, model="shifting")
    f = thermo.rocket(LOX_RP1, 2.6, 7.0e6, eps=20.0, model="frozen_chamber")
    t = thermo.rocket(LOX_RP1, 2.6, 7.0e6, eps=20.0, model="frozen_throat")
    assert f.Isp_vac < t.Isp_vac < s.Isp_vac
    # frozen pass uses only species above 1e-10 (ADR-002 finding 7); T1 measured 2.6e-7
    assert f.Tc == pytest.approx(s.Tc, rel=1e-6)
    for r in (f, t):
        assert all(map(math.isfinite, (r.c_star, r.Isp_vac, r.eps, r.Te)))
        assert r.eps == pytest.approx(20.0, rel=1e-4)
        assert any("frozen pass used" in w for w in r.warnings)


def test_PRP_02_frozen_with_condensed_products_raises_specific_error():
    """No numbers for frozen flow with condensed products (FR-T1-02): CEA's result is refused."""
    with pytest.raises(thermo.ThermoError) as e:
        thermo.rocket(KNSB, 65 / 35, 3.0e6, eps=8.0, model="frozen_chamber")
    assert e.value.code in ("FROZEN_CONDENSED_UNSUPPORTED", "FROZEN_CONDENSED_RANGE")
    assert "K2CO3" in e.value.why


def test_PRP_02_pe_and_eps_consistent():
    a = thermo.rocket(LOX_RP1, 2.6, 7.0e6, eps=20.0)
    b = thermo.rocket(LOX_RP1, 2.6, 7.0e6, pe=a.pe)
    assert b.eps == pytest.approx(20.0, rel=1e-4)
    assert b.Isp_vac == pytest.approx(a.Isp_vac, rel=1e-5)


def test_PRP_01_tp_equilibrium():
    r = thermo.equilibrium("TP", [["H2", 2.0, None], ["O2", 1.0, None]], 1.0e5, 3000.0,
                           basis="moles")
    assert r.T == 3000.0 and r.state.p == pytest.approx(1.0e5, rel=1e-6)
    assert 0.012 < r.M < 0.018
    assert r.source.startswith("NASA CEA ")


def test_PRP_01_hp_equals_rocket_chamber():
    r = thermo.rocket(LOX_RP1, 2.6, 7.0e6, eps=20.0)
    e = thermo.equilibrium("HP", [["RP-1", 1.0 / 3.6, 298.15], ["O2(L)", 2.6 / 3.6, 90.17]], 7.0e6)
    assert e.T == pytest.approx(r.Tc, rel=1e-6)
    assert e.M == pytest.approx(r.M, rel=1e-6)


def test_PRP_05_custom_reactants_all_verified_ingredients():
    """RQ3: every verified ingredient solves as a custom reactant (with N2O or KNO3)."""
    lib = thermo.library()
    for iid, rec in lib.items():
        if rec["status"] != "verified" or iid == "KNO3":
            continue
        ox = "KNO3" if iid in ("sorbitol", "sucrose") else "N2O"
        of = 1.857 if ox == "KNO3" else 7.0
        r = thermo.rocket({"fuel": [[iid, 1.0, 298.15]], "oxidizer": [[ox, 1.0, 298.15]]},
                          of, 3.0e6, eps=8.0)
        assert 1200 < r.Tc < 3800, iid
        assert 100 < r.Isp_vac < 330, iid


def test_PRP_05_knsb_condensed_products():
    r = thermo.rocket(KNSB, 65 / 35, 3.0e6, eps=8.0)
    condensed = {k for k, v in r.chamber.mole_fractions.items() if "(" in k and v > 1e-4}
    assert any(k.startswith("K2CO3") for k in condensed), condensed
    assert r.chamber.MW < r.chamber.M          # condensed species raise M (1/n) above MW
