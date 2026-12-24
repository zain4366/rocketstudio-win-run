"""T16 MC-02 (PLAN 8.9): the warm worker pool (the app's own engine workers, `--worker flight`): runs bit-identical to serial
for pool sizes 1 and 2, the watchdog stops a hung run and the pool goes on, cancel keeps the finished runs, warm-up flies."""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("rocketpy")

from t16_helpers import Collect, case_of, mc_project, serial  # noqa: E402

N = 8


@pytest.fixture(scope="module")
def case():
    return case_of(mc_project({"runs": 10}))


@pytest.fixture(scope="module")
def ref(case):
    from rocketstudio.mc import runner
    return runner.digest(serial(case, range(N)))


@pytest.mark.parametrize("n", [1, 2])
def test_pool_equals_serial(tmp_path, case, ref, n):
    from rocketstudio.mc import runner
    pool = runner.WorkerPool.dev(n, tmp_path)
    try:
        info = pool.warm()
        assert all(isinstance(i, dict) and i.get("apogee_m", 0) > 0 and i.get("attempts") == 0 for i in info), info
        got = Collect()
        st = pool.run(case, tmp_path, list(range(N))[::-1], got)        # another order: the result does not depend on it
        assert st["lost"] == [] and len(got.runs) == N
        assert runner.digest(got.runs) == ref
        assert all(r["attempts"] == 0 for r in got.runs.values())
    finally:
        pool.stop()


def test_watchdog_stops_a_hung_run(tmp_path, case, monkeypatch):
    from rocketstudio.mc import runner
    monkeypatch.setenv(runner.TEST_HOOKS_ENV, "1")
    c = dict(case, test={"hang": [2]}, watchdog_s=20.0)
    pool = runner.WorkerPool.dev(2, tmp_path)
    try:
        pool.warm()
        got = Collect()
        t0 = time.perf_counter()
        st = pool.run(c, tmp_path, list(range(6)), got)
        el = time.perf_counter() - t0
        assert st["watchdog"] == 1 and st["lost"] == []
        assert not got.runs[2]["ok"] and "watchdog" in got.runs[2]["error"]
        assert all(got.runs[i]["ok"] for i in (0, 1, 3, 4, 5)) and el < 120
        got2 = Collect()                                                  # the pool goes on after the hang
        pool.run(case, tmp_path, [6, 7], got2)
        assert all(r["ok"] for r in got2.runs.values())
    finally:
        pool.stop()


def test_cancel_keeps_finished_runs(tmp_path, case, ref):
    from rocketstudio.mc import runner
    pool = runner.WorkerPool.dev(2, tmp_path)
    try:
        pool.warm()
        cancel = threading.Event()
        got = Collect()

        def on(rec):
            got(rec)
            if len(got.runs) >= 3:
                cancel.set()
        pool.run(case, tmp_path, list(range(N)), on, cancel)
        kept = dict(got.runs)
        assert 3 <= len(kept) < N
        full = serial(case, sorted(kept))
        assert runner.digest(kept) == runner.digest(full)
    finally:
        pool.stop()


def test_case_file_and_key(tmp_path, case):
    from rocketstudio.mc import runner
    p1, k1 = runner.write_case(case, tmp_path)
    p2, k2 = runner.write_case(dict(case, watchdog_s=5.0, test={"hang": [1]}), tmp_path)
    assert k1 == k2 == runner.case_key(case)                              # test hooks and the watchdog are not the case
    assert runner.load_case(p1, k1)["seed"] == case["seed"]
    with pytest.raises(RuntimeError):
        runner.load_case(p1, "0" * 64)
