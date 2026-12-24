"""Shared helpers for the T6 sidecar tests: a running test server and a minimal WebSocket client
(RFC 6455, standard library only)."""

from __future__ import annotations

import base64
import http.client
import json
import os
import socket
import struct
import threading
import time

from rocketstudio.api import server

TOKEN = "t" * 64


class FakeEngines:
    """Engines that answer without processes (T2 test pattern) and record calls."""

    def __init__(self):
        self.calls = []
        self.interrupted = []

    def status(self):
        return {"thermo": {"state": "ready"}, "flight": {"state": "starting"}}

    def request(self, name, op, args, timeout=None, on_progress=None):
        self.calls.append((name, op, args))
        return {"echo": args, "engine": name, "op": op}

    def interrupt(self, name):
        self.interrupted.append(name)


def start(tmp_path, engines=None, **kw):
    ui = tmp_path / "ui"
    ui.mkdir(exist_ok=True)
    (ui / "index.html").write_text("<!doctype html><title>x</title>", encoding="utf-8")
    eng = engines or FakeEngines()
    sc = server.Sidecar(token=TOKEN, engines=eng, ui_dir=ui, app_info={"name": "X", "version": "0"},
                        log_dir=tmp_path / "logs", user_dir=tmp_path / "user",
                        export_dir=tmp_path / "exports", **kw)
    httpd = server.make_server(sc, port=0)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, sc, eng


def stop(httpd):
    httpd.sidecar.shutdown()
    httpd.shutdown()
    httpd.server_close()


def req(port, method, path, body=None, token=True, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    h = dict(headers or {})
    if token:
        h["X-RS-Token"] = TOKEN
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    if data is not None:
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        return r.status, json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return r.status, raw


class WSClient:
    """Just enough of a WebSocket client for the tests: handshake, text frames, close."""

    def __init__(self, port, path="/v1/ws", token=True, timeout=10.0):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {path} HTTP/1.1", f"Host: 127.0.0.1:{port}", "Upgrade: websocket",
                 "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        if token:
            lines.append(f"X-RS-Token: {TOKEN}")
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                break
            head += chunk
        self.status = int(head.split(b" ", 2)[1]) if head else 0
        self.headers = head.decode("latin-1")
        self.key = key
        self._buf = b""

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv(self, timeout=10.0):
        """Next text message as JSON (None on close)."""
        self.sock.settimeout(timeout)
        while True:
            b0, b1 = self._read(2)
            op, masked, ln = b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if masked else b""
            data = self._read(ln)
            if masked:
                data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
            if op == 0x8:
                return None
            if op == 0x1:
                return json.loads(data.decode("utf-8"))

    def events(self, job_id, until=("done", "failed", "cancelled"), timeout=20.0):
        out, end = [], time.monotonic() + timeout
        while time.monotonic() < end:
            m = self.recv(timeout=max(0.1, end - time.monotonic()))
            if m is None:
                break
            if m.get("type") == "job" and m["event"]["job_id"] == job_id:
                out.append(m["event"])
                if m["event"]["type"] in until:
                    break
        return out

    def close(self):
        try:
            payload = b"\x03\xe8"
            mask = os.urandom(4)
            self.sock.sendall(bytes([0x88, 0x80 | len(payload)]) + mask +
                              bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))
        except OSError:
            pass
        self.sock.close()
