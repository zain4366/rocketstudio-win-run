"""T21: Sobol estimators (MC-04), Latin hypercube and Iman-Conover (MC-07), the auto-stop rule (MC-09)."""

import math

import numpy as np
import pytest

from rocketstudio.mc import autostop, design as D, params as P, sobol


def rows(given):
    off = {k: {"on": False} for k in P.IDS}
    off.update(given)
    return P.resolve(off, {})


def test_ishigami_analytic_values():
    a = sobol.ishigami_analytic()
    assert a["S"] == pytest.approx([0.3139052, 0.4424111, 0.0], abs=1e-7)
    assert a["ST"] == pytest.approx([0.5575889, 0.4424111, 0.2436837], abs=1e-7)


def test_ishigami_estimates_close_at_moderate_n():
    r = sobol.ishigami_run(16384, 3, bootstrap=200)
    an = sobol.ishigami_analytic()
    assert max(abs(x - y) for x, y in zip(r["S"], an["S"])) < 0.03
    assert max(abs(x - y) for x, y in zip(r["ST"], an["ST"])) < 0.03
    for (lo, hi), v in zip(r["ST_ci"], r["ST"]):
        assert lo <= v <= hi
    assert r["bootstrap"] == 200 and r["level"] == 0.95


def test_estimate_on_an_additive_function_is_exact_in_expectation():
    g = np.random.default_rng(0)
    A, B = g.standard_normal((20000, 2)), g.standard_normal((20000, 2))
    f = lambda x: 2.0 * x[:, 0] + x[:, 1]           # noqa: E731
    ab = []
    for i in range(2):
        M = A.copy()
        M[:, i] = B[:, i]
        ab.append(f(M))
    s, st, v = sobol.estimate(f(A), f(B), ab)
    assert s == pytest.approx([0.8, 0.2], abs=0.03) and st == pytest.approx([0.8, 0.2], abs=0.03)


def _additive_flight(mean, n, seed):
    """An output like an apogee: mean +/- 63 m, four independent normal inputs with first-order indices 0.5, 0.3, 0.15 and 0.05."""
    w = np.sqrt([0.5, 0.3, 0.15, 0.05]) * 63.0
    g = np.random.default_rng(seed)
    A, B = g.standard_normal((n, 4)), g.standard_normal((n, 4))
    ab = []
    for i in range(4):
        M = A.copy()
        M[:, i] = B[:, i]
        ab.append(M @ w + mean)
    return A @ w + mean, B @ w + mean, ab


def test_indices_do_not_depend_on_a_constant_added_to_the_output():
    base = sobol.indices(*_additive_flight(0.0, 128, 5), bootstrap=200, seed=1)
    for mean in (1427.0, -3.0e5):
        r = sobol.indices(*_additive_flight(mean, 128, 5), bootstrap=200, seed=1)
        for k in ("S", "ST", "S_ci", "ST_ci"):
            assert np.allclose(r[k], base[k], rtol=0, atol=1e-7), (mean, k)


def test_interactions_are_bounded_by_the_total_indices():
    """Ishigami: the only interaction is x1-x3, 24 % of the variance, so sum(ST) = 1.244; an additive function has none."""
    ref = sobol.ishigami_analytic()
    inter = 1.0 - sum(ref["S"])
    assert sum(ref["ST"]) - 1.0 == pytest.approx(inter, abs=1e-12)
    runs = [sobol.ishigami_run(256, seed, bootstrap=200) for seed in range(20)]
    for key, est in (("sum_S_ci", "S"), ("sum_ST_ci", "ST")):                      # 95 % intervals: 16 of 20 is far below what they give
        assert sum(r[key][0] <= sum(ref[est]) <= r[key][1] for r in runs) >= 16, key
    assert sum(r["sum_ST_ci"][1] - 1.0 >= inter for r in runs) >= 16
    # a flight-like additive output at the page's smallest N: the first-order sum alone would claim interactions, the bound does not
    recs, n, groups = {}, 32, ["a", "b", "c", "d"]
    fA, fB, fAB = _additive_flight(1427.0, n, 5)
    for b, col in enumerate([fA, fB, *fAB]):
        for j, y in enumerate(col):
            recs[b * n + j] = {"ok": True, "out": {"apogee_agl_m": float(y)}}
    out = sobol.from_runs(recs, n, groups, ["apogee_agl_m"], bootstrap=300, seed=5)["apogee_agl_m"]
    assert 0.0 <= out["interactions_max"] <= 1.0 and out["interactions_max"] == pytest.approx(min(1.0, max(0.0, out["sum_ST_ci"][1] - 1.0)))
    assert out["sum_ST"] == pytest.approx(sum(r["ST"] for r in out["rows"]))


def test_first_order_of_a_flight_like_output_is_usable_at_the_default_n():
    err = np.array([sobol.estimate(*_additive_flight(1427.0, 128, s))[0] - [0.5, 0.3, 0.15, 0.05] for s in range(40)])
    assert np.sqrt(np.mean(err ** 2, axis=0)).max() < 0.2          # about 2 without the centring


@pytest.mark.parametrize("n", [10, 37, 200])
def test_lhs_one_sample_per_stratum(n):
    r = rows({"wind_speed": {"on": True, "sd": 0.2, "mode": "per_layer"}, "drag_scale": {"on": True, "sd": 0.6},
              "rail_inclination": {"on": True, "dist": "uniform", "half_range": 1.0},
              "thrust_scale": {"on": True, "dist": "custom", "values": [0.9, 1.0, 1.1]}})
    cols, V, U = D.matrix(r, 4, n, 2, [], sampling_kind="lhs")
    for c, (pid, it, row) in enumerate(cols):
        assert np.all(np.bincount(np.floor(U[:, c] * n).astype(int), minlength=n) == 1), pid
        if row["dist"] in ("normal", "uniform"):
            cnt = np.bincount(np.clip(np.floor(D.cdf(row, V[:, c]) * n).astype(int), 0, n - 1), minlength=n)
            assert np.all(cnt == 1), pid
    # the truncated factor never reaches the redraw limit
    dc = [c for c, (p, _, _) in enumerate(cols) if p == "drag_scale"][0]
    assert V[:, dc].min() > P.SCALE_MIN


def test_random_matrix_is_t16s_draws():
    from rocketstudio.mc import sampling
    r = rows({"thrust_scale": {"on": True, "sd": 0.02}, "chute_cd": {"on": True, "sd": 0.05}})
    cols, V, _ = D.matrix(r, 42, 8, 1, ["a", "b"])
    for i in range(8):
        s = sampling.sample(r, 42, i, 1, ["a", "b"])
        assert V[i, 0] == s["thrust_scale"] and V[i, 1] == s["chute_cd"]["a"] and V[i, 2] == s["chute_cd"]["b"]


def test_iman_conover_keeps_marginals_and_meets_the_target():
    r = rows({"structure_mass": {"on": True, "sd": 0.05}, "structure_cg": {"on": True, "sd": 0.005},
              "rail_heading": {"on": True, "dist": "custom", "values": [-2.0, 0.0, 2.0]}})
    R = [[1.0, 0.7, -0.4], [0.7, 1.0, 0.0], [-0.4, 0.0, 1.0]]
    cols, V, _ = D.matrix(r, 3, 800, 1, [], corr={"ids": ["structure_mass", "structure_cg", "rail_heading"], "matrix": R})
    _, V0, _ = D.matrix(r, 3, 800, 1, [])
    for c in range(3):
        assert np.array_equal(np.sort(V[:, c]), np.sort(V0[:, c]))
    A = D.spearman(V)
    assert np.max(np.abs(A - np.array(R))) < 0.02


@pytest.mark.parametrize("M,code", [([[1, 0.9, 0.9], [0.9, 1, -0.9], [0.9, -0.9, 1]], "MC_CORRELATION_NOT_PSD"),
                                    ([[1, 0.5, 0.0], [0.4, 1, 0.0], [0.0, 0.0, 1]], "MC_CORRELATION_INVALID"),
                                    ([[1, 1.5, 0.0], [1.5, 1, 0.0], [0.0, 0.0, 1]], "MC_CORRELATION_INVALID")])
def test_refused_matrices(M, code):
    r = rows({"structure_mass": {"on": True, "sd": 0.05}, "structure_cg": {"on": True, "sd": 0.005}, "thrust_scale": {"on": True}})
    with pytest.raises(D.DesignError) as e:
        D.validate({"ids": ["structure_mass", "structure_cg", "thrust_scale"], "matrix": M}, D.columns(r, 1, []))
    assert e.value.code == code
    if code == "MC_CORRELATION_NOT_PSD":
        assert "eigenvalue" in e.value.message


def test_per_device_inputs_cannot_be_correlated():
    r = rows({"chute_cd": {"on": True}, "thrust_scale": {"on": True}})
    with pytest.raises(D.DesignError) as e:
        D.validate({"ids": ["chute_cd", "thrust_scale"], "matrix": [[1, 0.5], [0.5, 1]]}, D.columns(r, 1, ["a"]))
    assert e.value.code == "MC_CORRELATION_INVALID"


# ---- the motor block: the rows of one calibration, jointly normal (MC-06, ADR-021 decision 6)

def _motor_rows():
    base = {"kind": "delta", "dist": "normal", "on": True, "items": None}
    return [dict(base, id="motor_rate", sd=0.02, min_delta=-0.9, max_delta=None), dict(base, id="motor_n", sd=0.01, min_delta=-0.3, max_delta=0.7),
            dict(base, id="motor_eta_cstar", sd=0.01, min_delta=-0.95, max_delta=0.1)]


def _block(rs, pearson):
    P_ = np.array(pearson)
    return {"ids": [r["id"] for r in rs], "pearson": P_.tolist(), "L": np.linalg.cholesky(P_).tolist(), "sd": [r["sd"] for r in rs],
            "lo": [r["min_delta"] for r in rs], "hi": [r["max_delta"] for r in rs]}


PEARSON = [[1.0, 0.6, -0.8], [0.6, 1.0, -0.3], [-0.8, -0.3, 1.0]]


def test_lhs_keeps_the_motor_blocks_rows_stratified_and_correlated():
    n = 400
    rs = _motor_rows()
    r = rows({"thrust_scale": {"on": True}}) + rs
    cols, V, _ = D.matrix(r, 7, n, 1, [], sampling_kind="lhs", block=_block(rs, PEARSON))
    _, V0, _ = D.matrix(r, 7, n, 1, [], sampling_kind="lhs")
    for c, (pid, _, row) in enumerate(cols):
        cnt = np.bincount(np.clip(np.floor(D.cdf(row, V[:, c]) * n).astype(int), 0, n - 1), minlength=n)
        assert np.all(cnt == 1), pid
        assert np.array_equal(np.sort(V[:, c]), np.sort(V0[:, c]))
    m = [c for c, (pid, _, _) in enumerate(cols) if pid.startswith("motor_")]
    want = 6.0 / math.pi * np.arcsin(np.array(PEARSON) / 2.0)          # the rank correlation of a joint normal with PEARSON
    assert np.max(np.abs(D.spearman(V[:, m]) - want)) < 0.02
    assert np.array_equal(V[:, 0], V0[:, 0])                      # the other inputs are not touched


def test_random_design_draws_the_motor_block_as_a_run_without_a_design_does():
    from rocketstudio.mc import sampling
    rs = _motor_rows()
    case = {"rows": rows({"thrust_scale": {"on": True}}) + rs, "seed": 11, "n_layers": 1, "device_ids": [], "motor_block": _block(rs, PEARSON)}
    plain = [sampling.sample_run(case, i) for i in range(6)]
    des = dict(case, mc_design={"kind": "matrix", "N": 6, "sampling": "random", "correlation": None, "key": "t21-test-random"})
    for i in range(6):
        s = sampling.sample_run(des, i)
        assert {k: v for k, v in s.items() if not k.startswith("_")} == {k: v for k, v in plain[i].items() if not k.startswith("_")}


def test_sobol_blocks_swap_the_motor_block_as_one_group():
    from rocketstudio.mc import sampling
    rs = _motor_rows()
    blk = _block(rs, PEARSON)
    case = {"rows": rows({"thrust_scale": {"on": True}}) + rs, "seed": 5, "n_layers": 1, "device_ids": [], "motor_block": blk,
            "mc_design": {"kind": "sobol", "N": 4, "groups": [["thrust_scale"], list(blk["ids"])], "correlation": None, "key": "t21-test-sobol"}}
    A, B = (sampling.sample_run(case, 1), sampling.sample_run(case, 5))
    a_thrust, a_motor = sampling.sample_run(case, 9), sampling.sample_run(case, 13)
    assert a_thrust["thrust_scale"] == B["thrust_scale"] and all(a_thrust[i] == A[i] for i in blk["ids"])
    assert a_motor["thrust_scale"] == A["thrust_scale"] and all(a_motor[i] == B[i] for i in blk["ids"])
    # the scatter's x (block A's matrix, module.sensitivity_run) are the values flown
    cols, VA, _ = D.matrix(case["rows"], 5, 4, 1, [], tag="sobol-A|", block=blk)
    assert {pid: VA[1, c] for c, (pid, _, _) in enumerate(cols)} == {k: v for k, v in A.items() if not k.startswith("_")}


def test_a_row_of_the_motor_block_takes_no_second_correlation():
    rs = _motor_rows()
    blk = _block(rs, PEARSON)
    r = rows({"structure_mass": {"on": True, "sd": 0.05}}) + rs
    with pytest.raises(D.DesignError) as e:
        D.matrix(r, 1, 20, 1, [], corr={"ids": ["structure_mass", "motor_n"], "matrix": [[1, 0.5], [0.5, 1]]}, block=blk)
    assert e.value.code == "MC_CORRELATION_INVALID" and "motor_n" in e.value.message


@pytest.mark.parametrize("n", [2, 3, 4])
def test_iman_conover_with_fewer_runs_than_inputs_keeps_the_marginals(n):
    X = np.random.default_rng(1).standard_normal((n, 3))
    Y = D.iman_conover(X, np.array([[1.0, 0.5, 0.2], [0.5, 1.0, 0.1], [0.2, 0.1, 1.0]]), 1)
    assert np.array_equal(np.sort(X, axis=0), np.sort(Y, axis=0))


def test_groups_merge_correlated_inputs():
    r = rows({"structure_mass": {"on": True, "sd": 0.05}, "structure_cg": {"on": True, "sd": 0.005}, "thrust_scale": {"on": True}})
    g = D.groups(D.columns(r, 1, []), {"ids": ["structure_mass", "structure_cg"], "matrix": [[1, 0.8], [0.8, 1]]})
    assert sorted(map(sorted, g)) == [["structure_cg", "structure_mass"], ["thrust_scale"]]


def test_autostop_rule_and_order_independence():
    rng = np.random.default_rng(5)
    recs = {i: {"index": i, "ok": True, "out": {"apogee_agl_m": 800 + 20 * float(rng.standard_normal()),
                                                 "landing_distance_m": 300 + 30 * abs(float(rng.standard_normal()))}} for i in range(6000)}
    cfg = autostop.settings({"on": True, "band": 0.005})
    stop = autostop.scan(recs, cfg)
    assert stop is not None and stop[0] >= 200
    w = autostop.Watch(cfg)
    for i in sorted(recs, reverse=True)[:-1]:
        w.feed(recs[i])                                    # nothing before run 0 arrives: no stop yet
    assert w.stop is None
    w.feed(recs[0])
    assert w.stop == stop
    # the stop holds by the rule, and one count earlier it did not
    am, asd = w.ap.means, w.ap.sds
    dm, dsd = w.di.means, w.di.sds
    k = stop[0]
    assert autostop.holds(am, asd, k, 0.005, 100) and autostop.holds(dm, dsd, k, 0.005, 100)
    assert not (autostop.holds(am, asd, k - 1, 0.005, 100) and autostop.holds(dm, dsd, k - 1, 0.005, 100))
    assert autostop.settings(None) is None and autostop.settings({"on": False}) is None


def test_autostop_skips_failed_runs():
    recs = {0: {"index": 0, "ok": False, "out": None}}
    w = autostop.Watch(autostop.settings({"on": True}))
    w.feed(recs[0])
    assert w.next == 1 and w.ap.k == 0
    assert math.isclose(autostop.BAND, 0.005) and autostop.WINDOW == 100 and autostop.MIN_RUNS == 200
