"""T16 MC-03, MC-05, MC-08 (PLAN 8.9): statistics table, landing ellipses and their coverage, the launch-field check (exact vs a
dense boundary test), convergence and histograms. NumPy only."""

from __future__ import annotations

import math

import numpy as np
import pytest

from rocketstudio.mc import stats as S

COV = np.array([[400.0, 150.0], [150.0, 100.0]])
MEAN = np.array([1200.0, -300.0])


def gauss(n, seed=7):
    rng = np.random.default_rng(seed)
    L = np.linalg.cholesky(COV)
    return (L @ rng.standard_normal((2, n))).T + MEAN


def test_plan_radii_give_plan_percentages():
    want = {"1sigma": 39.35, "2sigma": 86.47, "3sigma": 98.89, "95": 95.0}
    for key, _, r in S.LEVELS:
        assert abs(S.theory(r) * 100 - want[key]) < 0.005


def test_coverage_on_100k_gaussian_points_within_1_percent_of_theory():
    xy = gauss(100_000)
    for _, _, r in S.LEVELS:
        f = S.coverage(xy, r)
        assert abs(f - S.theory(r)) / S.theory(r) <= 0.01, (r, f)


def test_table_equals_numpy():
    x = list(np.random.default_rng(3).normal(10.0, 2.0, 333)) + [None]
    t = S.table(x)
    a = np.asarray([v for v in x if v is not None])
    assert t["n"] == 333 and t["mean"] == float(np.mean(a)) and t["sd"] == float(np.std(a, ddof=1))
    assert t["min"] == a.min() and t["max"] == a.max()
    assert [t["p5"], t["p50"], t["p95"]] == [float(v) for v in np.percentile(a, [5, 50, 95])]
    assert S.table([])["mean"] is None and S.table([1.0])["sd"] is None


def test_ellipse_axes_are_the_covariance_eigenvalues():
    xy = gauss(2000)
    e = S.ellipses(xy)
    lam = np.linalg.eigvalsh(np.cov(xy, rowvar=False, ddof=1))[::-1]
    for el in e["ellipses"]:
        assert abs((el["semi_major_m"] / el["r"]) ** 2 - lam[0]) / lam[0] < 1e-12
        assert abs((el["semi_minor_m"] / el["r"]) ** 2 - lam[1]) / lam[1] < 1e-12
        pts = np.asarray(el["polygon"])
        d2 = S.mahalanobis2(pts, np.asarray(e["mean"]), np.asarray(e["cov"]))
        assert np.allclose(d2, el["r"] ** 2, rtol=1e-9)
    # the major axis of COV points about 23 deg north of east (bearing ~ 67 deg)
    assert abs(e["major_axis_bearing_deg"] - 66.7) < 3.0


def test_degenerate_points_say_so():
    xy = [[float(i), 2.0 * i] for i in range(10)]
    e = S.ellipses(xy)
    assert e["degenerate"] and e["why"]
    assert S.ellipses([[0, 0], [1, 1]]) is None


FIELDS = {
    "holds": [[1000, -500], [1400, -500], [1400, -100], [1000, -100]],
    "cuts": [[1150, -350], [1250, -350], [1250, -250], [1150, -250]],
    "concave_notch": [[1000, -500], [1400, -500], [1400, -100], [1210, -100], [1205, -290], [1195, -290], [1190, -100], [1000, -100]],
    "elsewhere": [[0, 0], [100, 0], [100, 100], [0, 100]],
    "triangle": [[900, -600], [1500, -600], [1200, 100]],
    "wide_notch": [[1000, -500], [1400, -500], [1400, -100], [1240, -100], [1200, -330], [1160, -100], [1000, -100]],
}


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_field_fit_is_exact_against_a_dense_test(name):
    poly = FIELDS[name]
    for r in (1.0, 2.0, 2.4477, 3.0):
        f = S.field_fit(poly, MEAN, COV, r)
        assert f["fits"] == S.field_fit_dense(poly, MEAN, COV, r), (name, r, f)
        assert (f["margin_m"] >= 0) == f["fits"]


def test_field_fit_pass_and_warn():
    assert S.field_fit(FIELDS["holds"], MEAN, COV, 3.0)["fits"]
    assert not S.field_fit(FIELDS["cuts"], MEAN, COV, 3.0)["fits"]
    assert not S.field_fit(FIELDS["concave_notch"], MEAN, COV, 3.0)["fits"]     # a spike into the ellipse
    assert not S.field_fit(FIELDS["elsewhere"], MEAN, COV, 1.0)["fits"]


def test_simple_polygon():
    assert S.simple_polygon(FIELDS["holds"])[0]
    assert not S.simple_polygon([[0, 0], [1, 1], [1, 0], [0, 1]])[0]           # bow tie
    assert not S.simple_polygon([[0, 0], [1, 1]])[0]
    assert not S.simple_polygon([[0, 0], [1, 0], [2, 0]])[0]                    # no area
    assert not S.simple_polygon([[0, 0], [0, 0], [1, 1]])[0]


def test_convergence_ends_at_the_full_sample():
    a = list(np.random.default_rng(5).normal(800, 20, 250))
    d = list(np.random.default_rng(6).normal(400, 90, 250))
    c = S.convergence(a, d)
    t, u = S.table(a), S.table(d)
    assert c["n"][-1] == 250 and c["apogee_mean"][-1] == t["mean"] and c["apogee_sd"][-1] == t["sd"]
    assert c["distance_mean"][-1] == u["mean"] and c["distance_sd"][-1] == u["sd"]
    assert c["apogee_sd"][0] is None and abs(c["apogee_mean"][1] - np.mean(a[:2])) < 1e-12
    for k in (10, 100, 200):
        assert abs(c["apogee_sd"][k - 1] - np.std(a[:k], ddof=1)) < 1e-9


def test_histogram_counts_sum_to_the_runs():
    a = list(np.random.default_rng(8).normal(0.8, 0.02, 500))
    h = S.histogram(a)
    assert sum(h["counts"]) == 500 and len(h["edges"]) == len(h["counts"]) + 1 and 10 <= len(h["counts"]) <= 40
    h1 = S.histogram([3.0] * 5)
    assert sum(h1["counts"]) == 5
    assert S.histogram([None]) is None


def test_inside_mask():
    m = S.inside_mask([[1200, -300], [0, 0], [1399, -101]], FIELDS["holds"])
    assert list(m) == [True, False, True]


def test_whitening_margin_sign():
    f = S.field_fit(FIELDS["holds"], MEAN, COV, 1.0)
    assert f["fits"] and f["margin_sigma"] > 0 and f["margin_m"] > 0
    g = S.field_fit(FIELDS["cuts"], MEAN, COV, 3.0)
    assert g["margin_m"] < 0 and math.isfinite(g["margin_sigma"])
