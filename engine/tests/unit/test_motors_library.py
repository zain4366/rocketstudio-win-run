"""MOT-01..03: the local motor database: import, filters and facets, the compare tray of 6, class
letters from rocketstudio.units, favourites, re-index; MOT-02 download job against the fixture
transport (licence and source per file, full refresh, ThrustCurve's own parse kept for L1, the live
API's behaviour copied in the fixture); jobs that store nothing when cancelled, even when the cancel
arrives during the commit, and end within 200 ms of the cancel however many files they staged."""

import json
import threading
import time
from pathlib import Path

import pytest

from rocketstudio import units
from rocketstudio.core.jobs import JobManager
from rocketstudio.motors import curve, thrustcurve
from rocketstudio.motors.library import COMPARE_MAX, Library, LibraryError, Swap, commit
from rocketstudio.net import Client, OnlineSettings, grant_for_button
from rocketstudio.net.fixture import FixtureTransport

ROOT = Path(__file__).resolve().parents[3]
GEN_J = (ROOT / "data/motors/generic/generic-j.eng").read_bytes()


def items(n, tag=b""):
    return [{"name": f"m{i}.eng", "data": GEN_J + b"; %d %s\n" % (i, tag)} for i in range(n)]


def downloaded(tmp_path, motors=40, **kw):
    lib = Library(tmp_path)
    s = OnlineSettings(tmp_path)
    s.set_enabled(True)
    c = Client(grant_for_button("thrustcurve.download", s), transport=FixtureTransport(motors=motors, **kw), min_gap_s=0.0)
    return lib, c, s


def test_generic_motors_are_listed_with_classes_from_units(tmp_path):
    lib = Library(tmp_path)
    recs = lib.records()
    assert sorted(r["stats"]["class"] for r in recs) == ["H", "J", "M"]
    for r in recs:
        st = r["stats"]
        assert st["class"] == units.motor_class(st["total_impulse_Ns"])
        assert st["designation"] == units.motor_designation(st["total_impulse_Ns"], st["average_thrust_N"])
        assert r["badge"] == "ESTIMATE" and "generic - not a real product" in r["labels"] and r["thermo_source"]


def test_import_dedupes_reports_errors_and_filters(tmp_path):
    lib = Library(tmp_path)
    bad = [{"name": "bad.eng", "data": b"nonsense\n"}, {"name": "bad.rse", "data": b"<engine"}]
    out = lib.import_files(items(3) + items(1) + bad)
    assert out["added"] == 3 and out["duplicates"] == 1 and out["error_count"] == 2
    assert len(list((tmp_path / "motors/user").rglob("*.eng"))) == 3
    q = lib.query({"origins": ["user"]})
    assert q["matches"] == 3 and q["facets"]["origins"]["user"] == 3
    assert lib.query({"mine": True})["matches"] == 3                       # the generic motors
    assert lib.query({"class_min": "K"})["matches"] == 1                    # generic M only
    assert lib.query({"diameters_mm": [56]})["matches"] == 4
    assert lib.query({"text": "gen-m"})["matches"] == 1
    k = q["records"][0]["key"]
    lib.set_favourite(k, True)
    assert lib.query({"favourites": True})["records"][0]["key"] == k
    assert lib.remove(k)["removed"] == k and lib.query({"origins": ["user"]})["matches"] == 2
    with pytest.raises(LibraryError):
        lib.remove("generic:generic-h")


def test_compare_tray_holds_six(tmp_path):
    lib = Library(tmp_path)
    lib.import_files(items(5))
    keys = [r["key"] for r in lib.records()]
    six = lib.compare(keys[:COMPARE_MAX])
    assert len(six["series"]) == 6 and all(len(s["thrust_N"]) == len(six["t_s"]) for s in six["series"])
    with pytest.raises(LibraryError) as ei:
        lib.compare(keys[:COMPARE_MAX + 1])
    assert ei.value.code == "TOO_MANY"
    s = six["series"][0]
    pts = lib.get(s["key"])["points"]
    assert max(s["thrust_N"]) == pytest.approx(max(f for _, f in pts))


def test_download_keeps_licence_and_source_per_file(tmp_path):
    lib, c, _ = downloaded(tmp_path)
    out = thrustcurve.run_download(lib, c)
    man = thrustcurve.read_manifest(lib.tc_dir)
    assert out["files"] == len(man["files"]) == len(list((lib.tc_dir / "files").glob("*")))
    assert set(man["licence_counts"]) == {"PD", "free", "other", "unknown"}
    for e in man["files"]:
        assert e["licence"] in ("PD", "free", "other", "unknown") and e["data_source"] in ("cert", "mfr", "user")
        assert e["data_url"].startswith("https://www.thrustcurve.org/") and len(e["sha256"]) == 64
        rec = lib.get(f"tc:{e['simfile_id']}")
        assert rec["licence"]["class"] == e["licence"] and rec["source"]["data_source"] == e["data_source"]
        assert rec["stats"]["total_impulse_Ns"] == pytest.approx(e["tc_impulse_Ns"], rel=1e-9)       # L1 against our fixture
        assert rec["catalogue"]["total_impulse_Ns"] == e["catalogue"]["totImpulseNs"]
    paths = [r["path"] for r in c.requests]
    assert paths[0].endswith("metadata.json") and paths[-1].endswith("download.json")
    assert all((r["ids"] or 0) <= 20 for r in c.requests) and all(r["data"] == "both" for r in c.requests if r["path"].endswith("download.json"))


def test_search_sends_only_criteria_the_live_api_honours(tmp_path):
    """ADR-010 amendment 1: hasDataFiles and dataUpdatedSince match nothing on the live API (laptop
    round 1 stored 0 files); motors listed with dataFiles 0 are skipped here."""
    lib, c, _ = downloaded(tmp_path, motors=27)
    out = thrustcurve.run_download(lib, c)
    bodies = [r["body"] for r in c.transport.calls if r["path"].endswith("search.json")]
    assert bodies and all(set(b) == {"impulseClass", "availability", "maxResults"} for b in bodies)
    no_data = [m["motorId"] for m in c.transport.motors if m["dataFiles"] == 0]
    assert no_data and out["motors_without_data"] == len(no_data) and out["motors"] == 27 - len(no_data)
    asked = {i for r in c.transport.calls if r["path"].endswith("download.json") for i in r["body"]["motorIds"]}
    assert not asked & set(no_data)
    man = thrustcurve.read_manifest(lib.tc_dir)
    assert all(e["data_url"].startswith("https://www.thrustcurve.org/simfiles/") for e in man["files"])
    assert all(e["info_url"].startswith("https://www.thrustcurve.org/simfiles/") for e in man["files"])
    assert thrustcurve.site_url("https://evil.example/x") == "" and thrustcurve.site_url("/motors/a/") == "https://www.thrustcurve.org/motors/a/"


def test_a_download_with_nothing_to_store_fails_and_stores_nothing(tmp_path):
    lib, c, s = downloaded(tmp_path, motors=12)
    thrustcurve.run_download(lib, c)
    before = lib.state_hash()

    class Empty(FixtureTransport):
        def request(self, method, url, headers, data, timeout, max_bytes):
            st, h, raw, u = super().request(method, url, headers, data, timeout, max_bytes)
            if url.endswith("search.json"):
                raw = json.dumps({"criteria": [{"name": "impulseClass", "value": "A", "matches": 0}], "matches": 0, "results": []}).encode()
            return st, h, raw, u
    c2 = Client(grant_for_button("thrustcurve.download", s), transport=Empty(motors=12), min_gap_s=0.0)
    with pytest.raises(thrustcurve.DownloadError) as ei:
        thrustcurve.run_download(lib, c2)
    assert ei.value.code == "TC_NO_MOTORS"

    class Refused(FixtureTransport):
        def request(self, method, url, headers, data, timeout, max_bytes):
            st, h, raw, u = super().request(method, url, headers, data, timeout, max_bytes)
            if url.endswith("search.json"):
                raw = json.dumps({"criteria": [{"name": "impulseClass", "value": "A", "error": "unknown class"}], "results": []}).encode()
            return st, h, raw, u
    c3 = Client(grant_for_button("thrustcurve.download", s), transport=Refused(motors=12), min_gap_s=0.0)
    with pytest.raises(thrustcurve.DownloadError) as ei:
        thrustcurve.run_download(lib, c3)
    assert ei.value.code == "TC_SEARCH_REFUSED"
    assert lib.state_hash() == before and lib.staging_left() == 0


def test_every_download_is_a_full_refresh(tmp_path):
    lib, c, s = downloaded(tmp_path, motors=20)
    thrustcurve.run_download(lib, c)
    n = len(thrustcurve.read_manifest(lib.tc_dir)["files"])
    c2 = Client(grant_for_button("thrustcurve.download", s), transport=FixtureTransport(motors=10), min_gap_s=0.0)
    thrustcurve.run_download(lib, c2)                     # ThrustCurve now lists fewer motors
    man = thrustcurve.read_manifest(lib.tc_dir)
    assert 0 < len(man["files"]) < n and man["previous_download_utc"]
    on_disk = sorted(p.name for p in (lib.tc_dir / "files").iterdir())
    assert on_disk == sorted(e["file"] for e in man["files"])
    assert {r["key"] for r in lib.stored()} == {r["key"] for e in man["files"] for r in thrustcurve.record_for(lib.tc_dir, e)["records"]}
    assert Library.__module__ and _reaped(lib)


def _reaped(lib, timeout=10.0):
    from rocketstudio.motors.library import REAPER
    return REAPER.wait(timeout) and not any((lib.trash_dir or Path("/nonexistent")).glob("*"))


def test_reindex_rebuilds_the_same_records(tmp_path):
    lib, c, _ = downloaded(tmp_path, motors=12)
    thrustcurve.run_download(lib, c)
    lib.import_files(items(2))
    before = sorted(r["key"] for r in lib.stored())
    lib.index_path.unlink()
    assert lib.stored() == []
    lib.reindex()
    assert sorted(r["key"] for r in lib.stored()) == before


def _job(jm, fn):
    jid = jm.submit("t", fn)
    return jid


@pytest.mark.parametrize("which", ["import", "reindex", "download"])
def test_cancel_stores_nothing(tmp_path, which):
    lib, c, s = downloaded(tmp_path, motors=30, latency=0.05)
    lib.import_files(items(3, b"seed"))
    before, n0 = lib.state_hash(), len(lib.stored())
    jm = JobManager(1)
    big = items(400, b"x")
    fn = {"import": lambda ctx: lib.import_files(big, ctx), "reindex": lambda ctx: lib.reindex(ctx),
          "download": lambda ctx: thrustcurve.run_download(lib, c, ctx)}[which]
    if which == "reindex":            # enough files that the re-index is still running when the cancel comes
        thrustcurve.run_download(lib, Client(grant_for_button("thrustcurve.download", s), transport=FixtureTransport(motors=800), min_gap_s=0))
        before, n0 = lib.state_hash(), len(lib.stored())
    import threading as _th
    under_way = _th.Event()
    jm.add_listener(lambda jid, ev: under_way.set() if ev.get("type") == "progress" and ((ev.get("data") or {}).get("fraction") or 0) > 0 else None)
    jid = jm.submit(which, fn)
    assert under_way.wait(10)        # cancel once the job reports progress, not after a fixed sleep (round 2: a re-index of
    time.sleep(0.01)                 # 270 files could finish inside the old 50 ms)
    tc = time.time()
    jm.cancel(jid)
    job = jm.wait(jid, 5)
    assert job.state == "cancelled" and job.finished - tc < 0.2
    assert lib.state_hash() == before and len(lib.stored()) == n0 and lib.staging_left() == 0
    jm.shutdown()


def test_cancel_during_the_commit_rolls_back(tmp_path):
    lib = Library(tmp_path)
    lib.import_files(items(1, b"a"))
    before = lib.state_hash()

    class Ctx:
        cancelled = False
        job_id = "x"
        hooks = []

        def on_cancel(self, fn):
            self.hooks.append(fn)

        def seal(self):
            pass

        def check_cancelled(self):
            pass

        def progress(self, *a):
            pass
    ctx = Ctx()
    orig = commit.__globals__["commit"]

    def late(ctx_, apply, rollback):
        out = orig(ctx_, apply, rollback)
        ctx_.cancelled = True
        for h in ctx_.hooks:
            h()                                          # the cancel arrives just after the apply
        return out
    import rocketstudio.motors.library as L
    L.commit = late
    try:
        lib.import_files(items(2, b"b"), ctx)
    finally:
        L.commit = orig
    assert lib.state_hash() == before


def test_curve_helpers():
    pts = [[0.5, 10.0], [1.0, 0.0]]
    assert curve.impulse(pts) == pytest.approx(5.0)
    st = curve.stats(pts)
    assert st["class"] == "B" and st["designation"] == "B 5"
    assert curve.parse_delays("4-6-8") == {"seconds": [4.0, 6.0, 8.0], "plugged": False, "unparsed": False}
    assert curve.parse_delays("P")["plugged"] is True
    assert len(curve.mini(pts, 10)) == 11
    g = curve.on_grid([pts, [[0.2, 1.0], [0.4, 0.0]]])
    assert g["thrust_N"][1][-1] == 0.0
    assert json.dumps(g)


def test_cancel_while_the_commit_moves_files_is_cancelled_with_nothing_shown(tmp_path, monkeypatch):
    """The e2e dry run found it: a cancel during the commit announced "cancelled" while the index
    still listed the files. The job waits for the rollback before it ends."""
    import os as _os
    import threading as _th
    import rocketstudio.motors.library as L
    lib = Library(tmp_path)
    real = _os.replace
    inside = _th.Event()

    def slow(a, b):
        inside.set()
        time.sleep(0.05)
        return real(a, b)
    jm = JobManager(1)
    seen = {}
    jm.add_listener(lambda jid, ev: seen.setdefault("n", len(lib.stored())) if ev["type"] == "cancelled" else None)
    real_apply = L.Swap.apply

    def apply(self):
        monkeypatch.setattr(L.os, "replace", slow)
        try:
            real_apply(self)
        finally:
            monkeypatch.setattr(L.os, "replace", real)
    monkeypatch.setattr(L.Swap, "apply", apply)
    jid = jm.submit("imp", lambda ctx: lib.import_files(items(300, b"slow"), ctx))
    assert inside.wait(10)                               # inside the commit's renames
    jm.cancel(jid)
    job = jm.wait(jid, 10)
    end = time.monotonic() + 2.0
    while "n" not in seen and time.monotonic() < end:      # listeners hear the event just after wait() returns
        time.sleep(0.005)
    assert job.state == "cancelled" and seen.get("n") == 0 and lib.stored() == [] and lib.staging_left() == 0
    assert not any((tmp_path / "motors/user").rglob("*.eng"))
    jm.shutdown()


@pytest.mark.parametrize("delay", [0.02, 0.15, 0.4, 0.8])
def test_cancel_ends_within_200_ms_whatever_the_job_was_doing(tmp_path, monkeypatch, delay):
    """T10 laptop round 1: a UI cancel of a 5,000-file import took 432 ms (the staging folder was
    deleted before the job could end, and a commit in progress held the cancel). The delete now runs
    in the background and the commit is renames only; slow renames and deletes (as on Windows with
    an antivirus) must not hold the cancel either."""
    import os as _os
    import shutil as _sh
    import rocketstudio.motors.library as L
    lib = Library(tmp_path)
    lib.import_files(items(3, b"seed"))
    before = lib.state_hash()
    real_rm, real_rep = _sh.rmtree, _os.replace

    def slow_rm(p, *a, **k):
        time.sleep(0.5)
        return real_rm(p, *a, **k)

    def slow_rep(a, b):
        time.sleep(0.003)
        return real_rep(a, b)
    monkeypatch.setattr(L.shutil, "rmtree", slow_rm)
    monkeypatch.setattr(L.os, "replace", slow_rep)
    jm = JobManager(1)
    jid = jm.submit("imp", lambda ctx: lib.import_files(items(2000, b"big"), ctx))
    time.sleep(delay)
    tc = time.time()
    jm.cancel(jid)
    job = jm.wait(jid, 10)
    took = job.finished - tc
    if job.state == "cancelled":
        assert took < 0.2, took
        assert lib.state_hash() == before and lib.staging_left() == 0
    else:                                                  # finished before the cancel arrived
        assert job.state == "done"
    assert _reaped(lib, 30)
    jm.shutdown()


@pytest.mark.parametrize("which", ["import", "reindex", "download"])
def test_a_cancel_after_the_change_is_in_is_refused_and_the_job_says_done(tmp_path, monkeypatch, which):
    """Found by T24a: the cancel arrived when the import had stored its motors and was putting its staging folder away. The backups were gone
    with that folder, so nothing could be taken back, and the job said "cancelled" with the motors in the library."""
    lib, c, _s = downloaded(tmp_path, motors=5)
    lib.import_files(items(3, b"seed"))
    jm, ids, answers, writes = JobManager(1), [], [], []
    fn = {"import": lambda ctx: lib.import_files(items(20, b"late"), ctx), "reindex": lambda ctx: lib.reindex(ctx),
          "download": lambda ctx: thrustcurve.run_download(lib, c, ctx)}[which]
    real_discard, real_apply = Library.discard, Swap.apply

    def apply(self):
        real_apply(self)
        writes.append(lib.state_hash())

    def discard(self, p):
        real_discard(self, p)
        answers.append(jm.cancel(ids[0]))
    monkeypatch.setattr(Swap, "apply", apply)
    monkeypatch.setattr(Library, "discard", discard)
    gate = threading.Event()
    ids.append(jm.submit(which, lambda ctx: gate.wait(10) and fn(ctx)))
    gate.set()
    job = jm.wait(ids[0], 30)
    assert answers == [False] and job.state == "done" and [e["type"] for e in jm.events(ids[0])][-1] == "done"
    assert writes == [lib.state_hash()]                      # what was stored stays
    if which == "import":
        assert job.result["added"] == 20 and len({k for k in job.result["keys"]} & {x["key"] for x in lib.stored()}) == 20
    jm.shutdown()


def test_a_cancel_that_comes_at_any_moment_tells_the_truth(tmp_path):
    """Sixty imports, each cancelled a little later than the one before: "cancelled" means nothing stored, "done" means everything."""
    lib = Library(tmp_path)
    jm, seen = JobManager(1), set()
    t0 = time.perf_counter()
    lib.import_files(items(40, b"timing"))
    run_s = time.perf_counter() - t0
    for k in range(60):
        before = {x["key"] for x in lib.stored()}
        jid = jm.submit("imp", lambda ctx, k=k: lib.import_files(items(40, b"n%d-" % k), ctx))
        time.sleep(run_s * 1.5 * k / 60)
        accepted = jm.cancel(jid)
        job = jm.wait(jid, 10)
        new = {x["key"] for x in lib.stored()} - before
        assert job.state == ("cancelled" if accepted else "done") and len(new) == (0 if accepted else 40), (k, job.state, accepted, len(new))
        assert job.finished is not None
        seen.add(job.state)
    assert "cancelled" in seen
    jm.shutdown()


def test_a_rollback_that_fails_is_an_error_and_no_cancel(tmp_path, monkeypatch):
    lib = Library(tmp_path)
    jm, ids = JobManager(1), []
    real_apply = Swap.apply

    def apply(self):
        real_apply(self)
        canceller = threading.Thread(target=jm.cancel, args=(ids[0],))
        canceller.start()
        while not jm.get(ids[0]).cancel_requested:
            time.sleep(0.001)

    def rollback(self):
        raise PermissionError("another program holds the index open")
    monkeypatch.setattr(Swap, "apply", apply)
    monkeypatch.setattr(Swap, "rollback", rollback)
    gate = threading.Event()
    ids.append(jm.submit("imp", lambda ctx: gate.wait(10) and lib.import_files(items(5, b"stuck"), ctx)))
    gate.set()
    job = jm.wait(ids[0], 10)
    assert job.state == "failed" and job.error["code"] == "ROLLBACK_FAILED" and "holds the index open" in job.error["why"]
    assert len(lib.stored()) == 5                             # they are in, and the job said so
    jm.shutdown()


def test_query_pages_with_offset(tmp_path):
    """Round 2: with 1,944 downloaded files the first 500 rows by class held no H, J or M motor; the
    page fetches the next rows with an offset so every match can be listed."""
    lib = Library(tmp_path)
    lib.import_files(items(30, b"page"))
    all_keys = [r["key"] for r in lib.query({"limit": 5000})["records"]]
    a = lib.query({"limit": 12})
    b = lib.query({"limit": 12, "offset": 12})
    c = lib.query({"limit": 12, "offset": 24})
    assert a["matches"] == len(all_keys) and b["offset"] == 12
    assert [r["key"] for r in a["records"] + b["records"] + c["records"]] == all_keys[:36]
