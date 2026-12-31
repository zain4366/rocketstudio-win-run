"""T26, LIQ-08, LIQ-14, LIQ-15: heat flux, jacket, film. The marches of a whole engine are in test_t26_module; here one gas and one jacket."""

from __future__ import annotations

import math

import numpy as np
import pytest
from t26_helpers import preset, refused, solve, solved

from rocketstudio.liquid import film, heat
from rocketstudio.liquid.library import LiquidError


def test_LIQ_14_formulas_against_their_closed_forms():
    assert heat.nusselt(1000.0, 5.0) == 4.36
    f = (0.79 * math.log(1e5) - 1.64) ** -2
    assert heat.nusselt(1e5, 1.0) == pytest.approx(f / 8.0 * (1e5 - 1000.0), rel=1e-12)                                     # Pr = 1: the bracket of Gnielinski's formula is one
    assert heat.nusselt(2300.0 + 1e-6, 1.0) == pytest.approx(4.36, rel=1e-6) and heat.nusselt(4000.0 - 1e-6, 1.0) == pytest.approx(heat.nusselt(4000.0, 1.0), rel=1e-6)
    assert heat.friction(1000.0, 0.0) == 0.064 and heat.friction(1e5, 0.0) == pytest.approx(0.0179, rel=5e-3)               # Moody's smooth pipe
    assert heat.rough_gain(1e5, 1.0, 0.0) == 1.0 and 1.0 < heat.rough_gain(1e5, 1.0, 0.01) < 4.0
    assert heat.channel(2e-3, 3e-3, 1e-3)["d"] == pytest.approx(4.0 * 6e-6 / 10e-3)


def test_LIQ_14_stations_crowd_at_the_throat():
    s = np.linspace(0.0, 1.0, 2001)
    at = heat.crowded(s, 0.6, 0.05, 0.0, 1.0, 100)
    d = np.diff(at)
    assert at[0] == 0.0 and at[-1] == 1.0 and np.all(d > 0)
    assert abs(at[int(np.argmin(d))] - 0.6) < 0.02 and 3.5 < d[0] / d.min() < 4.2
    back = heat.crowded(s, 0.6, 0.05, 1.0, 0.0, 100)
    assert np.allclose(back[::-1], at, atol=1e-9)


def test_LIQ_14_channels_that_do_not_fit_are_refused():
    e = refused(preset("gas_generator", cooling={"regenerative": {"channels": 400, "rib_m": 0.002}}))
    assert e.code == "CHANNELS_DO_NOT_FIT" and e.field == "cooling.regenerative.channels" and e.fix


def test_LIQ_08_gas_falls_steadily_along_the_nozzle():
    """The gas table once put a second narrowest place at the throat, and the wall temperature jumped between stations."""
    j = solved("gas_generator")["cooling"]["jacket"]["curves"]
    x, p, T = np.array(j["x_m"]), np.array(j["gas_p_Pa"]), np.array(j["wall_hot_K"])
    o = np.argsort(x)
    x, p, T = x[o], p[o], T[o]
    assert np.all(np.diff(p) < 1e-6 * p[0])
    near = np.abs(x) < 0.3 * (x[-1] - x[0])
    bend = np.abs(np.diff(T[near], 2))
    assert bend.max() < 0.02 * T.max()                              # no saw teeth: neighbouring slopes agree


def test_LIQ_08_the_flux_peaks_near_the_throat_and_falls_with_a_hotter_wall():
    cool = {"kind": "none"}
    a, b = (solve(preset("pressure_fed", cooling={**cool, "wall_K": t}))["cooling"]["flux"] for t in (600.0, 1200.0))
    assert a["wall_K"] == 600.0 and abs(a["flux_max_x_m"]) < 0.02 and a["flux_max_W_m2"] > b["flux_max_W_m2"] > 0 and a["heat_load_W"] > b["heat_load_W"]


def test_LIQ_14_the_heat_given_is_the_heat_taken():
    for name in ("gas_generator", "expander"):
        j = solved(name)["cooling"]["jacket"]
        assert j["heat_into_coolant_W"] == pytest.approx(j["heat_from_flux_W"], rel=2e-3)
        c = j["curves"]
        assert c["x_m"] == sorted(c["x_m"]) and c["coolant_K"][0] > c["coolant_K"][-1] and c["coolant_Pa"][0] < c["coolant_Pa"][-1]           # counterflow: in at the nozzle, out at the injector
        assert j["coolant_rise_K"] == pytest.approx(c["coolant_K"][0] - c["coolant_K"][-1], rel=0.02) and j["pressure_drop_Pa"] == pytest.approx(c["coolant_Pa"][-1] - c["coolant_Pa"][0], rel=0.05)


def test_LIQ_14_a_coolant_that_would_boil_is_refused():
    e = refused(preset("gas_generator", operating={"pc_Pa": 8.0e5}, propellant={"oxidizer": "LOX", "fuel": "ethanol"}, target={"value": 3000.0}))
    assert e.code in ("COOLANT_BOILS", "COOLANT_TWO_PHASE") and e.fix


def test_LIQ_15_effectiveness():
    assert film.effectiveness(0.01, 0.0, 0.05, 0.05) == 1.0
    values = [film.effectiveness(0.01, d, 0.05, 0.05) for d in (0.02, 0.1, 0.5, 2.0)]
    assert values == sorted(values, reverse=True) and 0 < values[-1] < values[0] <= 1.0
    assert film.effectiveness(0.01, 0.5, 0.05, 0.10) > film.effectiveness(0.01, 0.5, 0.05, 0.05)


def test_LIQ_15_a_film_cools_and_costs():
    a = solve(preset("gas_generator", cooling={"film": {"fraction": 0.0}}))
    b = solved("gas_generator")
    assert a["cooling"]["film"] is None
    assert b["cooling"]["jacket"]["wall_max_K"] < a["cooling"]["jacket"]["wall_max_K"] - 20.0 and b["performance"]["isp_vac_s"] < a["performance"]["isp_vac_s"]
    assert b["cooling"]["film"]["core_of"] > b["operating"]["of"]


def test_LIQ_15_a_film_that_takes_the_fuel_away_is_refused():
    e = refused(preset("gas_generator", cooling={"film": {"fraction": 0.28}}))
    assert e.code == "FILM_TOO_LARGE" and e.field == "cooling.film.fraction"
    with pytest.raises(LiquidError) as x:
        film.film_fluid("MMH")
    assert x.value.code == "FILM_PROPERTIES_MISSING" and "no published data" in x.value.message
