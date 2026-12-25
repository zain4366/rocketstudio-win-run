"""WebSocket for job events (PLAN 9 Sidecar API: "progress over WebSocket"). Standard library only.

`GET /v1/ws[?since=<seq>]` upgrades to a WebSocket (RFC 6455, text frames, no extensions). The
server first sends {"type": "hello", "seq": <latest event seq>}, then every job event with a seq
above `since` that the job manager still holds (replay, so a client that connects after
POST /v1/jobs misses nothing), then events as they happen:

    {"type": "job", "event": {"seq", "job_id", "type", "time", "data"}}

Within one job, events arrive in strictly increasing seq order (queued -> started -> progress*
-> done | failed | cancelled); duplicates between replay and live delivery are dropped per job.
Messages from the client are ignored except close and ping. The socket closes when the server
shuts down or the client goes away.
"""

from __future__ import annotations

import base64
import hashlib
import json
import queue
import select
import socket
import struct
import threading
from typing import Any

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_CLIENT_FRAME = 1 << 16


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def frame(payload: bytes, opcode: int = 0x1) -> bytes:
    n = len(payload)
    if n < 126:
        head = struct.pack(">BB", 0x80 | opcode, n)
    elif n < 1 << 16:
        head = struct.pack(">BBH", 0x80 | opcode, 126, n)
    else:
        head = struct.pack(">BBQ", 0x80 | opcode, 127, n)
    return head + payload


class Hub:
    """Fans job-manager events out to connected sockets."""

    def __init__(self, jobs: Any):
        self.jobs = jobs
        self._lock = threading.Lock()
        self._clients: list[queue.Queue] = []
        self.closed = False
        jobs.add_listener(self._on_event)

    def _on_event(self, job_id: str, ev: dict) -> None:
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            q.put(ev)

    def push(self, kind: str, data: dict) -> None:
        """T25: something the page must know now that is no job (the agent server's question to the user). Not replayed: the page asks for the
        state itself after a reconnect."""
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            q.put({"push": kind, "data": data})

    def latest_seq(self) -> int:
        evs = [e["seq"] for j in self.jobs.list() for e in self.jobs.events(j["id"])]
        return max(evs, default=0)

    def replay(self, since: int) -> list[dict]:
        out = []
        for j in self.jobs.list():
            out.extend(self.jobs.events(j["id"], since))
        return sorted(out, key=lambda e: e["seq"])

    def register(self) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._clients.append(q)
        return q

    def unregister(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def close(self) -> None:
        self.closed = True
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            q.put(None)


def _read_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("client closed")
        buf += chunk
    return buf


def _read_client_frame(sock: socket.socket) -> tuple[int, bytes]:
    b0, b1 = _read_exact(sock, 2)
    op, ln = b0 & 0x0F, b1 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", _read_exact(sock, 2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", _read_exact(sock, 8))[0]
    if ln > MAX_CLIENT_FRAME:
        raise ConnectionError("client frame too large")
    mask = _read_exact(sock, 4) if b1 & 0x80 else b""
    data = _read_exact(sock, ln)
    if mask:
        data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
    return op, data


def serve(sock: socket.socket, hub: Hub, since: int | None) -> None:
    """Run one WebSocket connection until either side closes. Called after the 101 response."""
    q = hub.register()
    last: dict[str, int] = {}
    sock.settimeout(None)

    def send_json(obj: dict) -> None:
        sock.sendall(frame(json.dumps(obj, default=str).encode("utf-8")))

    def send_event(ev: dict) -> None:
        if "push" in ev:
            return send_json({"type": "push", "kind": ev["push"], "data": ev["data"]})
        jid = ev["job_id"]
        if ev["seq"] <= last.get(jid, 0):
            return
        last[jid] = ev["seq"]
        send_json({"type": "job", "event": ev})

    try:
        send_json({"type": "hello", "seq": hub.latest_seq()})
        if since is not None:
            for ev in hub.replay(since):
                send_event(ev)
        while not hub.closed:
            try:
                ev = q.get(timeout=0.25)
            except queue.Empty:
                ev = False
            if ev is None:
                break
            if ev:
                send_event(ev)
                while True:                          # drain what is queued, in arrival order
                    try:
                        ev = q.get_nowait()
                    except queue.Empty:
                        break
                    if ev is None:
                        raise ConnectionError("server closing")
                    send_event(ev)
            readable, _, _ = select.select([sock], [], [], 0)
            if readable:
                op, data = _read_client_frame(sock)
                if op == 0x8:
                    sock.sendall(frame(data[:2], 0x8))
                    return
                if op == 0x9:
                    sock.sendall(frame(data, 0xA))
        try:
            sock.sendall(frame(b"\x03\xe9", 0x8))       # 1001 going away
        except OSError:
            pass
    except (ConnectionError, OSError, ValueError):
        pass
    finally:
        hub.unregister(q)
