"""Injector models (HYB-08): Dyer NHNE with SPI and HEM beside it; the gas orifice (T19)."""

import math

import pytest

from t19_helpers import require_coolprop

require_coolprop()

from rocketstudio.hybrid import injector, n2o  # noqa: E402

A = math.pi * 0.0015 ** 2 / 4


def test_HYB_08_spi_formula_and_single_phase_region():
    s = n2o.sat(280.0)
    P1 = s.p + 1.2e6
    f = injector.two_phase(280.0, P1, s.p + 0.3e6, 0.77, A)          # P2 above Pv: no flashing
    assert f.regime == "single_phase"
    assert f.spi == pytest.approx(0.77 * A * math.sqrt(2 * s.rho_l * 0.9e6), rel=1e-12)
    assert f.dyer == f.spi == f.hem


def test_HYB_08_dyer_between_hem_and_spi_with_kappa_weights():
    """Saturated liquid upstream (kappa = 1), downstream above the critical pressure: Dyer is the kappa-weighted mean."""
    s = n2o.sat(290.0)
    f0 = injector.two_phase(290.0, s.p, 1.0e6, 0.6, A)
    pcr = f0.p_crit_hem
    for P2 in (pcr + 0.05e6, pcr + 0.4e6, 0.5 * (pcr + s.p)):
        f = injector.two_phase(290.0, s.p, P2, 0.6, A)
        k = math.sqrt((s.p - P2) / (s.p - P2))
        assert f.kappa == pytest.approx(k, rel=1e-12)
        assert f.dyer == pytest.approx(k / (1 + k) * f.spi + 1 / (1 + k) * f.hem, rel=1e-12)
        assert min(f.spi, f.hem) <= f.dyer <= max(f.spi, f.hem)


def test_HYB_08_dyer_chokes_below_the_critical_pressure():
    """FR-T19-01 decision A: below HEM's critical pressure the Dyer flow stays at its critical value; SPI keeps rising beside it."""
    s = n2o.sat(280.0)
    P1 = s.p + 1.26e6                      # subcooled: HEM chokes at Pv, so Dyer is SPI to Pv
    ref = 0.77 * A * math.sqrt(2 * s.rho_l * (P1 - s.p))
    for dp in (1.4e6, 2.0e6, 3.0e6, 4.0e6):
        f = injector.two_phase(280.0, P1, P1 - dp, 0.77, A)
        assert f.dyer == pytest.approx(ref, rel=1e-6)
        assert min(f.spi, f.hem) <= f.dyer <= max(f.spi, f.hem)
    s = n2o.sat(290.0)
    a = injector.two_phase(290.0, s.p, 1.0e6, 0.6, A)
    b = injector.two_phase(290.0, s.p, 0.5e6, 0.6, A)
    assert a.dyer == pytest.approx(b.dyer, rel=1e-12) and b.spi > a.spi


def test_saturated_upstream_gives_kappa_one():
    s = n2o.sat(290.0)
    f = injector.two_phase(290.0, s.p, 0.5 * (s.p + injector.two_phase(290.0, s.p, 1e6, 0.6, A).p_crit_hem), 0.6, A)
    assert f.kappa == pytest.approx(1.0, rel=1e-9)
    assert f.dyer == pytest.approx(0.5 * (f.spi + f.hem), rel=1e-12)


def test_hem_choked_flux_does_not_depend_on_downstream_below_critical():
    s = n2o.sat(285.0)
    a = injector.two_phase(285.0, s.p, 0.5e6, 0.7, A)
    b = injector.two_phase(285.0, s.p, 0.3e6, 0.7, A)
    assert a.choked_hem and b.choked_hem
    assert a.hem == pytest.approx(b.hem, rel=1e-9)


def test_upstream_below_vapour_pressure_is_refused():
    s = n2o.sat(285.0)
    with pytest.raises(injector.InjectorError) as e:
        injector.two_phase(285.0, s.p * 0.95, 1e6, 0.7, A)
    assert e.value.code == "INJECTOR_UPSTREAM_FLASHING"


def test_gas_orifice_choked_value():
    g, R, T, p = 1.4, 8.314462618 / 0.0319988, 293.15, 6e6
    m, ch = injector.gas(p, T, 1e6, g, R, 1.0, 0.8, 1e-5)
    ref = 0.8 * 1e-5 * p * math.sqrt(g / (R * T)) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
    assert ch and m == pytest.approx(ref, rel=1e-12)
    m2, ch2 = injector.gas(p, T, 5.5e6, g, R, 1.0, 0.8, 1e-5)
    assert not ch2 and 0 < m2 < m


def test_size_area_round_trip():
    s = n2o.sat(288.0)
    a = injector.size_area("dyer", 288.0, s.p, 2.5e6, 0.65, 0.5)
    assert injector.two_phase(288.0, s.p, 2.5e6, 0.65, a).dyer == pytest.approx(0.5, rel=1e-12)
