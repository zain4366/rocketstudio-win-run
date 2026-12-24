"""SET-06 / ADR-003 / ADR-010: rocketstudio.net is the one way out, closed by default.

The master switch is OFF on a new data folder; only a listed Download button gets a grant, and only
with the switch ON; every request checks the switch again, allows https to the grant's hosts only,
refuses redirects, keeps >= 1 s between requests, retries at most 3 times honouring Retry-After, and
a cancel ends a waiting request at once. No real network is used: the fixture transport answers."""

import sys
import threading
import time
from pathlib import Path

import pytest

from rocketstudio.net import Client, NetError, OnlineSettings, grant_for_button, read_log
from rocketstudio.net.fixture import FixtureTransport
from rocketstudio.net import transport as tmod

ROOT = Path(__file__).resolve().parents[3]
TC = "https://www.thrustcurve.org/api/v1/"


class Ctx:
    """Minimal job context: cancel() from another thread."""

    def __init__(self):
        self.cancelled = False
        self.job_id = "t"

    def check_cancelled(self):
        from rocketstudio.core.jobs import JobCancelled
        if self.cancelled:
            raise JobCancelled("t")

    def on_cancel(self, fn):
        pass

    def progress(self, f, m=""):
        pass


def on(tmp_path) -> OnlineSettings:
    s = OnlineSettings(tmp_path)
    s.set_enabled(True)
    return s


def code(fn):
    with pytest.raises(NetError) as ei:
        fn()
    return ei.value.code


def test_switch_is_off_on_a_new_data_folder_and_after_a_bad_file(tmp_path):
    s = OnlineSettings(tmp_path)
    assert s.enabled() is False and s.get()["enabled"] is False
    (tmp_path / "online_data.json").write_text('{"enabled": "yes"}', encoding="utf-8")
    assert s.enabled() is False
    (tmp_path / "online_data.json").write_text("not json", encoding="utf-8")
    assert s.enabled() is False
    s.set_enabled(True)
    assert s.enabled() is True
    s.set_enabled(False)
    assert s.enabled() is False
    with pytest.raises(NetError):
        s.set_enabled("true")


def test_refusals_send_nothing(tmp_path):
    tr = FixtureTransport(motors=4)
    s = OnlineSettings(tmp_path)
    assert code(lambda: grant_for_button("thrustcurve.download", s)) == "ONLINE_OFF"
    s.set_enabled(True)
    assert code(lambda: grant_for_button("weather.download", s)) == "UNKNOWN_BUTTON"
    assert code(lambda: grant_for_button(None, s)) == "UNKNOWN_BUTTON"
    g = grant_for_button("thrustcurve.download", s)
    from rocketstudio.net.core import Grant
    fake = Grant(button="thrustcurve.download", source="thrustcurve", hosts=("www.thrustcurve.org",), settings=s)
    assert code(lambda: Client(fake, transport=tr)) == "NO_GRANT"
    assert code(lambda: Client(object(), transport=tr)) == "NO_GRANT"
    c = Client(g, transport=tr, min_gap_s=0.0)
    assert code(lambda: c.post_json("http://www.thrustcurve.org/api/v1/metadata.json", {})) == "TLS_REQUIRED"
    assert code(lambda: c.post_json("https://example.com/api/v1/metadata.json", {})) == "HOST_NOT_ALLOWED"
    assert code(lambda: c.post_json("https://www.thrustcurve.org.evil.com/x", {})) == "HOST_NOT_ALLOWED"
    s.set_enabled(False)
    assert code(lambda: c.post_json(TC + "metadata.json", {})) == "ONLINE_OFF"
    assert tr.calls == []
    s.set_enabled(True)
    red = Client(g, transport=FixtureTransport(motors=4, redirect_to="https://cdn.example.com/x"), min_gap_s=0.0)
    assert code(lambda: red.post_json(TC + "metadata.json", {})) == "REDIRECT_REFUSED"


def test_urllib_transport_refuses_redirects():
    h = tmod._NoRedirect()
    with pytest.raises(NetError) as ei:
        h.redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example/")
    assert ei.value.code == "REDIRECT_REFUSED"


def test_switch_turned_off_during_a_job_stops_the_next_request(tmp_path):
    s = on(tmp_path)
    tr = FixtureTransport(motors=6)
    c = Client(grant_for_button("thrustcurve.download", s), transport=tr, min_gap_s=0.0)
    c.post_json(TC + "metadata.json", {})
    s.set_enabled(False)
    assert code(lambda: c.post_json(TC + "search.json", {"impulseClass": "A"})) == "ONLINE_OFF"
    assert len(tr.calls) == 1


def test_spacing_retry_after_and_user_agent(tmp_path):
    s = on(tmp_path)
    clock = [0.0]
    sleeps = []

    def sleep(d):
        sleeps.append(d)
        clock[0] += d
    tr = FixtureTransport(motors=6, fail=(503, 3.0, 1), sleep=lambda d: None)
    c = Client(grant_for_button("thrustcurve.download", s), transport=tr, clock=lambda: clock[0], sleep=sleep)
    c.post_json(TC + "metadata.json", {})
    c.post_json(TC + "search.json", {"impulseClass": "A"})
    gaps = [r["gap_s"] for r in c.requests if r["gap_s"] is not None]
    assert gaps and min(gaps) >= 1.0 - 1e-9
    assert c.requests[0]["status"] == 503 and c.requests[1]["gap_s"] >= 3.0 - 1e-9      # Retry-After 3 s honoured
    assert "offline desktop app" in tr.calls[0]["headers"]["User-Agent"]
    log = read_log(s)
    assert log["requests"] == 3 and log["hosts"] == ["www.thrustcurve.org"]


def test_gives_up_after_three_attempts(tmp_path):
    s = on(tmp_path)
    tr = FixtureTransport(motors=2, fail=(503, 0.0, 10))
    c = Client(grant_for_button("thrustcurve.download", s), transport=tr, min_gap_s=0.0, backoff_s=(0.0, 0.0))
    assert code(lambda: c.post_json(TC + "metadata.json", {})) == "DOWNLOAD_FAILED"
    assert len(tr.calls) == 3


def test_cancel_ends_a_slow_request_at_once(tmp_path):
    s = on(tmp_path)
    tr = FixtureTransport(motors=2, latency=2.0)
    c = Client(grant_for_button("thrustcurve.download", s), transport=tr, min_gap_s=0.0)
    ctx = Ctx()
    t = {}

    def cancel_soon():
        time.sleep(0.3)
        t["at"] = time.perf_counter()
        ctx.cancelled = True
    threading.Thread(target=cancel_soon).start()
    from rocketstudio.core.jobs import JobCancelled
    with pytest.raises(JobCancelled):
        c.post_json(TC + "metadata.json", {}, ctx)
    assert (time.perf_counter() - t["at"]) < 0.2


def test_fixture_transport_is_refused_when_frozen(monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_NET_FIXTURE", "1")
    assert isinstance(tmod.default_transport(), FixtureTransport)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with pytest.raises(NetError) as ei:
        tmod.default_transport()
    assert ei.value.code == "FIXTURE_REFUSED"


def test_only_rocketstudio_net_touches_the_network():
    sys.path.insert(0, str(ROOT / "tools"))
    import verify_T10
    assert verify_T10.choke_point_problems(ROOT) == []
