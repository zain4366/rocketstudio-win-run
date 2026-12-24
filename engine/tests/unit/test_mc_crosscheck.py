"""T16 verify_T16 R1's harness (development only): RocketPy 1.13.0's own MonteCarlo on the objects our adapter builds, with the
same dispersions (on the rebuilt Calisto: RocketPy's own loop does not clean a flight in which two devices trigger at one sampling
node, which T15's clean_solution does for ours, so the T14 dual-deployment rocket fails there); no dispersion reproduces our
nominal flight; plotting is blocked and never called; no network attempt."""

from __future__ import annotations

import pytest

pytest.importorskip("rocketpy")

from t16_helpers import calisto_project, case_of  # noqa: E402


def _case():
    from rocketstudio.mc import crosscheck as X
    return case_of(calisto_project({"runs": 10, "parameters": X.mc_parameters()}))


def test_parameters_are_the_xc_set():
    from rocketstudio.mc import crosscheck as X
    from rocketstudio.mc import params as P
    p = X.mc_parameters()
    assert sorted(k for k, v in p.items() if v.get("on")) == sorted(X.XC_PARAMETERS) and set(p) == set(P.IDS)


def test_zero_dispersion_and_a_short_rocketpy_mc(tmp_path):
    from rocketstudio.mc import crosscheck as X
    case = _case()
    z = X.zero_dispersion(case)
    assert z["apogee_rel"] == 0.0 and z["rail_exit_ours_m_s"] == z["rail_exit_rocketpy_m_s"] and z["landing_apart_m"] < 5.0
    r = X.rocketpy_mc(case, 6, folder=str(tmp_path))
    assert r["n"] == 6 and r["failed"] == 0 and r["plots_called"] == 0 and r["network_attempts"] == 0 and r["values_finite"]
    assert len(set(r["values"]["apogee_agl_m"])) == 6                      # dispersed
    # RocketPy's inputs log without its Function arrays: the 500-run laptop cross-check once wrote ~20 MB per run
    size = (tmp_path / "rocketpy_mc.inputs.txt").stat().st_size
    assert size < 6 * 200_000, size
    r2 = X.rocketpy_mc(case, 6, folder=str(tmp_path / "again"))
    assert r2["values"] == r["values"]                                     # seeded: reproducible


def test_plot_counter_blocks_plotting():
    from rocketstudio.mc import crosscheck as X
    from rocketpy.plots.monte_carlo_plots import _MonteCarloPlots
    with X.PlotCounter() as pc:
        with pytest.raises(RuntimeError):
            _MonteCarloPlots.ellipses(None)
        assert pc.n == 1
    assert _MonteCarloPlots.ellipses.__name__ == "ellipses"


def test_compare():
    from rocketstudio.mc import crosscheck as X
    a = {k: [1.0, 2.0, 3.0, 4.0] for k in X.XC_QUANTITIES}
    b = {k: [1.5, 2.5, 3.5, 4.5] for k in X.XC_QUANTITIES}
    q = X.compare(a, b)
    assert q["apogee_agl_m"]["ours"]["n"] == 4 and q["apogee_agl_m"]["sd_ratio_sq"] == 1.0 and q["apogee_agl_m"]["z"] < 0
