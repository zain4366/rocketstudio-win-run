"""Sidecar HTTP server (PLAN 9 Sidecar API; ADR-003 rule 3; ADR-007): token, host check,
static files, error shape, routing to engines. Standard library only; runs in the cloud."""

import http.client
import json
import threading

import pytest

from rocketstudio.api import server
from rocketstudio.api.engines import EngineError

TOKEN = "t" * 64


class FakeEngines:
    def __init__(self):
        self.calls = []

    def status(self):
        return {"thermo": {"state": "ready"}, "flight": {"state": "starting"}}

    def request(self, name, op, args, timeout=None):
        self.calls.append((name, op, args))
        if args.get("fail"):
            raise EngineError("BAD_INPUT", "bad input", why="test", fix="change it", field="of")
        return {"echo": args, "engine": name, "op": op}


@pytest.fixture()
def srv(tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<!doctype html><title>x</title>", encoding="utf-8")
    (ui / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    report = tmp_path / "selftest.json"
    eng = FakeEngines()
    sc = server.Sidecar(token=TOKEN, engines=eng, ui_dir=ui, app_info={"name": "X", "version": "0"},
                        selftest_path=report, log_dir=tmp_path)
    httpd = server.make_server(sc, port=0)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    yield httpd.server_port, eng, report, sc
    httpd.shutdown()
    httpd.server_close()


def req(port, method, path, body=None, headers=None, token=True, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = dict(headers or {})
    if token:
        h["X-RS-Token"] = TOKEN
    if host is not None:
        h["Host"] = host
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    if data is not None:
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r, raw


def test_no_token_is_refused_with_error_shape(srv):
    port, *_ = srv
    r, raw = req(port, "GET", "/v1/status", token=False)
    assert r.status == 401
    err = json.loads(raw)
    assert set(err) == {"code", "message", "why", "fix", "field"}


def test_wrong_token_is_refused(srv):
    port, *_ = srv
    r, _ = req(port, "GET", "/v1/status", token=False, headers={"X-RS-Token": "x" * 64})
    assert r.status == 401


def test_auth_sets_cookie_and_redirects(srv):
    port, *_ = srv
    r, _ = req(port, "GET", f"/auth?token={TOKEN}", token=False)
    assert r.status == 303
    assert r.getheader("Location") == "/"
    cookie = r.getheader("Set-Cookie")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and TOKEN in cookie
    r2, _ = req(port, "GET", "/v1/status", token=False, headers={"Cookie": cookie.split(";")[0]})
    assert r2.status == 200


def test_auth_with_bad_token_is_forbidden(srv):
    port, *_ = srv
    r, _ = req(port, "GET", "/auth?token=nope", token=False)
    assert r.status == 403


def test_foreign_host_header_is_refused(srv):
    """DNS-rebinding defence: only 127.0.0.1:<port> or localhost:<port> are served."""
    port, *_ = srv
    r, _ = req(port, "GET", "/v1/status", host=f"evil.example:{port}")
    assert r.status == 403


def test_status_lists_engines_and_app(srv):
    port, *_ = srv
    r, raw = req(port, "GET", "/v1/status")
    assert r.status == 200
    s = json.loads(raw)
    assert s["engines"]["thermo"]["state"] == "ready"
    assert s["app"]["name"] == "X"
    assert s["selftest"] is True


def test_index_has_security_headers(srv):
    port, *_ = srv
    r, raw = req(port, "GET", "/")
    assert r.status == 200
    csp = r.getheader("Content-Security-Policy")
    assert "default-src 'self'" in csp and "connect-src 'self'" in csp
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert r.getheader("Cache-Control") == "no-store"


def test_static_file_and_traversal(srv):
    port, *_ = srv
    r, raw = req(port, "GET", "/static/app.js")
    assert r.status == 200 and raw == b"console.log(1)"
    assert "javascript" in r.getheader("Content-Type")
    for bad in ("/static/../secret.txt", "/static/%2e%2e/secret.txt", "/static/..%5csecret.txt"):
        r, _ = req(port, "GET", bad)
        assert r.status == 404, bad


def test_thermo_route_forwards_to_engine(srv):
    port, eng, *_ = srv
    body = {"propellants": {"fuel": [["RP-1", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]},
            "of": 2.6, "pc": 7.0e6, "eps": 20.0}
    r, raw = req(port, "POST", "/v1/thermo/rocket", body=body)
    assert r.status == 200, raw
    out = json.loads(raw)
    assert out["engine"] == "thermo" and out["op"] == "rocket"
    assert eng.calls[-1][2]["of"] == 2.6


def test_flight_route_forwards_to_engine(srv):
    port, eng, *_ = srv
    r, raw = req(port, "POST", "/v1/flight/calisto_example", body={})
    assert r.status == 200, raw
    assert eng.calls[-1][:2] == ("flight", "calisto_example")


def test_engine_error_keeps_error_shape(srv):
    port, *_ = srv
    r, raw = req(port, "POST", "/v1/thermo/rocket",
                 body={"propellants": {}, "of": 1, "pc": 1, "eps": 2, "fail": True})
    assert r.status == 422
    err = json.loads(raw)
    assert err["code"] == "BAD_INPUT" and err["field"] == "of"


def test_bad_json_is_400(srv):
    port, *_ = srv
    r, raw = req(port, "POST", "/v1/thermo/rocket", body=b"{not json")
    assert r.status == 400
    assert json.loads(raw)["code"] == "BAD_JSON"


def test_thermo_input_validation(srv):
    port, *_ = srv
    r, raw = req(port, "POST", "/v1/thermo/rocket", body={"propellants": {}, "of": "x", "pc": 7e6, "eps": 20})
    assert r.status == 400
    assert json.loads(raw)["field"] == "of"


def test_body_too_large_is_413(srv):
    port, *_ = srv
    r, _ = req(port, "POST", "/v1/thermo/rocket", body=b"x" * (2 * 1024 * 1024))
    assert r.status == 413


def test_unknown_route_404_and_method_405(srv):
    port, *_ = srv
    r, _ = req(port, "GET", "/v1/nothing")
    assert r.status == 404
    r, _ = req(port, "GET", "/v1/thermo/rocket")
    assert r.status == 405


def test_marks_and_selftest_report_written(srv):
    port, _, report, _ = srv
    r, _ = req(port, "POST", "/v1/telemetry/mark", body={"name": "shell_visible", "epoch_ms": 123.0})
    assert r.status == 200
    r, _ = req(port, "POST", "/v1/selftest/report", body={"ui_results": {"thermo": {"ok": True}}})
    assert r.status == 200
    rep = json.loads(report.read_text(encoding="utf-8"))
    assert rep["marks"]["shell_visible"] == 123.0
    assert rep["ui_results"]["thermo"]["ok"] is True
    assert "engines" in rep and "sidecar" in rep
    assert "name" not in rep["app"]  # product name only in constants.json (verify_T0 C4)


def test_bind_makes_no_reverse_dns_lookup(monkeypatch, tmp_path):
    """HTTPServer.server_bind would call socket.getfqdn('127.0.0.1'), a DNS query (T2 capture)."""
    import socket

    def boom(*a, **k):
        raise AssertionError("socket.getfqdn called: reverse DNS lookup")

    monkeypatch.setattr(socket, "getfqdn", boom)
    sc = server.Sidecar(token=TOKEN, engines=FakeEngines(), ui_dir=tmp_path, app_info={})
    httpd = server.make_server(sc, port=0)
    assert httpd.server_port > 0 and httpd.server_name == "127.0.0.1"
    httpd.server_close()
