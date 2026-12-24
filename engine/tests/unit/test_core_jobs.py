"""Job system for the sidecar (PLAN 9 Sidecar API: job id, progress events, cancel)."""

import threading
import time

import pytest

from rocketstudio.core import jobs


@pytest.fixture
def jm():
    m = jobs.JobManager(max_workers=1)
    yield m
    m.shutdown()


def steps(ctx, n):
    for i in range(n):
        ctx.check_cancelled()
        ctx.progress((i + 1) / n, f"step {i + 1}")
        time.sleep(0.005)
    return {"done": n}


def test_job_progress_events_in_order(jm):
    jid = jm.submit("test", steps, n=5)
    job = jm.wait(jid, timeout=5)
    assert job.state == "done" and job.result == {"done": 5} and job.progress == 1.0
    ev = jm.events(jid)
    assert [e["type"] for e in ev] == ["queued", "started"] + ["progress"] * 5 + ["done"]
    assert [e["seq"] for e in ev] == sorted(e["seq"] for e in ev) and len({e["seq"] for e in ev}) == len(ev)
    fr = [e["data"]["fraction"] for e in ev if e["type"] == "progress"]
    assert fr == sorted(fr) and fr[-1] == 1.0
    assert jm.events(jid, since=ev[3]["seq"]) == ev[4:]
    assert job.as_dict()["id"] == jid and job.as_dict()["state"] == "done"


def test_job_cancel_running(jm):
    started = threading.Event()
    hook = []

    def forever(ctx):
        ctx.on_cancel(lambda: hook.append("killed"))
        started.set()
        while True:
            ctx.check_cancelled()
            time.sleep(0.005)

    jid = jm.submit("loop", forever)
    assert started.wait(2)
    t = time.perf_counter()
    assert jm.cancel(jid) is True
    job = jm.wait(jid, timeout=2)
    assert job.state == "cancelled" and time.perf_counter() - t < 1.0
    assert hook == ["killed"] and jm.events(jid)[-1]["type"] == "cancelled"
    assert jm.cancel(jid) is False


def test_job_cancel_queued(jm):
    gate = threading.Event()
    first = jm.submit("block", lambda ctx: gate.wait(5))
    second = jm.submit("never", steps, n=3)
    assert jm.cancel(second) is True
    gate.set()
    assert jm.wait(first, timeout=5).state == "done"
    j2 = jm.wait(second, timeout=5)
    assert j2.state == "cancelled" and "started" not in [e["type"] for e in jm.events(second)]


def test_job_failure_reports_error_dict(jm):
    class Coded(RuntimeError):
        def as_dict(self):
            return {"code": "BAD_EPS", "message": "eps must be >= 1", "why": "", "fix": "", "field": "eps"}

    def bad(ctx):
        raise Coded("x")

    job = jm.wait(jm.submit("bad", bad), timeout=5)
    assert job.state == "failed" and job.error["code"] == "BAD_EPS" and job.error["field"] == "eps"
    job = jm.wait(jm.submit("bad2", lambda ctx: 1 / 0), timeout=5)
    assert job.state == "failed" and job.error["code"] == "JOB_EXCEPTION" and "ZeroDivisionError" in job.error["why"]


def test_job_unknown_id(jm):
    with pytest.raises(jobs.JobError) as e:
        jm.get("nope")
    assert e.value.code == "NO_SUCH_JOB"


def test_job_listener_receives_events(jm):
    seen = []
    jm.add_listener(lambda job_id, ev: seen.append(ev["type"]))
    jm.wait(jm.submit("t", steps, n=2), timeout=5)
    assert seen[0] == "queued" and seen[-1] == "done"


def test_a_sealed_job_refuses_a_cancel_and_ends_done(jm):
    sealed, go = threading.Event(), threading.Event()

    def store(ctx):
        ctx.seal()
        sealed.set()
        assert go.wait(5)
        return "stored"
    jid = jm.submit("store", store)
    assert sealed.wait(5)
    assert jm.cancel(jid) is False
    go.set()
    job = jm.wait(jid, 5)
    assert job.state == "done" and job.result == "stored" and not job.cancel_requested


def test_seal_after_a_cancel_raises(jm):
    started, go = threading.Event(), threading.Event()

    def store(ctx):
        started.set()
        assert go.wait(5)
        ctx.seal()
        return "stored"
    jid = jm.submit("store", store)
    assert started.wait(5)
    assert jm.cancel(jid) is True
    go.set()
    job = jm.wait(jid, 5)
    assert job.state == "cancelled" and job.result is None


@pytest.mark.parametrize("end", ["done", "failed", "cancelled"])
def test_the_end_time_and_the_event_are_there_as_soon_as_the_state_is(end):
    """Found by T24a: the state was set a moment before the end time, so a reader could see a finished job without one."""
    def fn(ctx):
        if end == "failed":
            raise RuntimeError("x")
        if end == "cancelled":
            raise jobs.JobCancelled("x")
    m, job, seen = jobs.JobManager(max_workers=1), jobs.Job(id="w", kind="t"), []

    class Lock:
        """The queue's own lock; it notes what a reader could see each time it is let go."""
        real = m._lock

        def __enter__(self):
            return self.real.__enter__()

        def __exit__(self, *a):
            seen.append((job.state, job.finished is not None, bool(job.events) and job.events[-1]["type"]))
            return self.real.__exit__(*a)
    m._lock, m._jobs["w"] = Lock(), job
    m._run(job, fn, {})
    ended = [s for s in seen if s[0] in jobs.TERMINAL]
    assert job.state == end and ended and all(s == (end, True, end) for s in ended), seen
    m.shutdown()
