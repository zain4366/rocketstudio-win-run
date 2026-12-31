"""T31 (RPT-03, UX-F5) over HTTP: videos and picture sequences into the export folder; the page has encoded them, the sidecar only looks and writes."""

from __future__ import annotations

import http.client
import json
import socket
from pathlib import Path

import pytest

from rocketstudio.api import t31_video as V
from t6_helpers import TOKEN, req, start, stop

MP4 = b"\0\0\0\x20ftypisom" + b"m" * 500
WEBM = b"\x1a\x45\xdf\xa3" + b"w" * 500
PNG = V.PNG + b"p" * 60


@pytest.fixture()
def app(tmp_path):
    httpd, sc, _ = start(tmp_path)
    sc.export_dir = tmp_path / "out"
    yield httpd.server_port, tmp_path / "out"
    stop(httpd)


def raw(port, path, data, method="POST"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, path, data, {"X-RS-Token": TOKEN, "Content-Type": "application/octet-stream"})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def test_videos_are_saved_as_they_are_and_never_over_another(app):
    port, out = app
    for ext, data in ((".mp4", MP4), (".webm", WEBM)):
        st, a = raw(port, f"/v1/video/save?name=my%20flight{ext}", data)
        assert st == 200 and Path(a["path"]) == out / f"my flight{ext}" and a["bytes"] == len(data) and Path(a["path"]).read_bytes() == data
    st, b = raw(port, "/v1/video/save?name=my%20flight.mp4", MP4 + b"2")
    assert st == 200 and Path(b["path"]).name == "my flight (1).mp4" and (out / "my flight.mp4").read_bytes() == MP4
    st, c = raw(port, "/v1/video/save?name=..%2F..%2Fup%3A%3F.webm", WEBM)
    assert st == 200 and Path(c["path"]).parent == out                         # never outside the folder
    assert not [p for p in out.iterdir() if p.name.endswith(".part")]


@pytest.mark.parametrize(("name", "data", "code"), [("a.mp4", WEBM, "NOT_A_VIDEO"), ("a.webm", MP4, "NOT_A_VIDEO"), ("a.exe", MP4, "NOT_A_VIDEO"), ("a", MP4, "NOT_A_VIDEO"), ("a.mp4", b"", "BAD_LENGTH"), ("", MP4, "BAD_FILENAME")])
def test_what_is_no_video_is_refused(app, name, data, code):
    port, out = app
    st, a = raw(port, f"/v1/video/save?name={name}", data)
    assert st == 400 and a["code"] == code and a["message"] and not (out.is_dir() and list(out.iterdir()))


def test_a_video_that_is_too_large_or_ends_early(app, monkeypatch):
    port, out = app
    monkeypatch.setattr(V, "VIDEO_MAX", 400)
    st, a = raw(port, "/v1/video/save?name=a.mp4", MP4)
    assert st == 413 and a["code"] == "BODY_TOO_LARGE" and a["fix"]
    monkeypatch.undo()
    with socket.create_connection(("127.0.0.1", port), timeout=30) as s:
        s.sendall(f"POST /v1/video/save?name=a.mp4 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-RS-Token: {TOKEN}\r\nContent-Length: 5000\r\n\r\n".encode() + MP4)
        s.shutdown(socket.SHUT_WR)
        got = s.recv(4096)
    assert b" 400 " in got.split(b"\r\n")[0] and not (out.is_dir() and list(out.iterdir()))


def test_a_picture_sequence_from_begin_to_end(app):
    port, out = app
    st, s = req(port, "POST", "/v1/video/sequence", {"name": "burn", "frames": 3})
    assert st == 200 and Path(s["path"]) == out / "burn pictures"
    for k in (0, 2, 1):
        st, a = raw(port, f"/v1/video/frame?id={s['id']}&index={k}", PNG + bytes([k]))
        assert st == 200 and a["file"] == f"burn_{k + 1:04d}.png"
    assert a["left"] == 0
    for q, data, code in ((f"id={s['id']}&index=3", PNG, "BAD_FRAME"), (f"id={s['id']}&index=x", PNG, "BAD_FRAME"), (f"id={s['id']}&index=1", MP4, "NOT_A_PNG")):
        st, a = raw(port, f"/v1/video/frame?{q}", data)
        assert st == 400 and a["code"] == code
    st, a = req(port, "POST", "/v1/video/end", {"id": s["id"], "keep": True})
    assert st == 200 and a["files"] == 3 and [p.name for p in sorted((out / "burn pictures").iterdir())] == ["burn_0001.png", "burn_0002.png", "burn_0003.png"]
    assert (out / "burn pictures" / "burn_0002.png").read_bytes() == PNG + b"\x01"
    st, a = req(port, "POST", "/v1/video/end", {"id": s["id"], "keep": True})
    assert st == 404 and a["code"] == "UNKNOWN_SEQUENCE"


def test_a_cancelled_sequence_leaves_nothing_and_touches_nothing_else(app):
    port, out = app
    first = req(port, "POST", "/v1/video/sequence", {"name": "burn", "frames": 2})[1]
    raw(port, f"/v1/video/frame?id={first['id']}&index=0", PNG)
    req(port, "POST", "/v1/video/end", {"id": first["id"], "keep": True})
    again = req(port, "POST", "/v1/video/sequence", {"name": "burn", "frames": 2})[1]
    raw(port, f"/v1/video/frame?id={again['id']}&index=0", PNG)
    assert Path(again["path"]).name == "burn pictures (1)"
    assert req(port, "POST", "/v1/video/end", {"id": again["id"], "keep": False})[0] == 200
    assert [p.name for p in out.iterdir()] == ["burn pictures"] and len(list((out / "burn pictures").iterdir())) == 1
    for frames in (0, -1, V.FRAMES_MAX + 1, 1.5, True, "3", None):
        st, a = req(port, "POST", "/v1/video/sequence", {"name": "x", "frames": frames})
        assert st == 400 and a["code"] == "BAD_FRAMES"


def test_the_routes_ask_for_the_right_method(app):
    port, _ = app
    for path in ("/v1/video/save", "/v1/video/sequence", "/v1/video/frame", "/v1/video/end", "/v1/cfd/frames/keep", "/v1/cfd/frames/drop"):
        assert req(port, "GET", path)[0] == 405
    for path in ("/v1/cfd/frames", "/v1/cfd/frames/field", "/v1/flight/replay"):
        assert req(port, "POST", path, {})[0] == 405
    assert req(port, "GET", "/v1/video/nothing")[0] == 404 and req(port, "GET", "/v1/cfd/frames/nothing")[0] == 404
