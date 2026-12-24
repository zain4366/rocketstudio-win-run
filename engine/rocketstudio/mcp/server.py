"""The agent server's listener (API-04; T25, ADR-025 decision 7): 127.0.0.1 only, a key of its own, off until the user switches it on.

Every request must come with the key (`Authorization: Bearer ...`), name this address as its host, and, if it comes from a web page, a page of
this address: a page in a browser that finds the port can do nothing with it. POST only; no stream, no session. Stopping closes the socket
and refuses what still runs.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .protocol import MAX_BODY, Protocol

HOST = "127.0.0.1"                  # never a setting
PORT = 47625
PATH = "/mcp"


class Keys:
    """The key and the port, kept in the user's own data folder so that an agent set up once stays set up. Never whether the server is on."""

    def __init__(self, folder: Path | None):
        self.path = Path(folder) / "agent.json" if folder else None
        self.key, self.port = "", PORT
        try:
            d = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
            if isinstance(d.get("key"), str) and len(d["key"]) >= 32:
                self.key = d["key"]
            if isinstance(d.get("port"), int) and 1024 <= d["port"] <= 65535:
                self.port = d["port"]
        except (OSError, ValueError, AttributeError):
            pass
        if not self.key:
            self.renew()

    def renew(self) -> str:
        self.key = secrets.token_urlsafe(32)
        self.save()
        return self.key

    def save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"key": self.key, "port": self.port}, f)
            os.replace(tmp, self.path)
        except OSError:
            pass                                                             # the key then holds until the app closes


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"                                    # on Windows it would let two programs share the port

    def __init__(self, *a: Any) -> None:
        self.open: set[Any] = set()                                          # the connections agents hold
        super().__init__(*a)

    def process_request(self, request: Any, client_address: Any) -> None:
        self.open.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request: Any) -> None:
        self.open.discard(request)
        super().shutdown_request(request)

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exc_info()[1], OSError):                       # an agent that hung up, or was hung up on, is no fault
            super().handle_error(request, client_address)

    def hang_up(self) -> None:
        from ..api.server import hang_up
        for s in list(self.open):
            hang_up(s)

    def server_bind(self) -> None:
        from ..api.server import keep_port
        keep_port(self.socket)
        self.socket.bind(self.server_address)                                # not HTTPServer's own: it looks the host's name up
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = HOST, self.server_address[1]


class AgentServer:
    def __init__(self, protocol: Protocol, keys: Keys):
        self.protocol, self.keys = protocol, keys
        self._http: _Server | None = None
        self._thread: threading.Thread | None = None
        self.calls = 0
        self.refused = 0

    @property
    def running(self) -> bool:
        return self._http is not None

    @property
    def port(self) -> int | None:
        return self._http.server_port if self._http else None

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port or self.keys.port}{PATH}"

    def start(self) -> None:
        if self._http:
            return
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version, sys_version = "agent", ""
            timeout = 300

            def log_message(self, *a: Any) -> None:
                pass

            def _send(self, status: int, body: dict | None = None, extra: dict | None = None) -> None:
                data = json.dumps(body, ensure_ascii=False, allow_nan=False, default=str).encode("utf-8") if body is not None else b""
                self.send_response(status)
                for k, v in {"Content-Type": "application/json", "Content-Length": str(len(data)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **(extra or {})}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _refuse(self, status: int, message: str, extra: dict | None = None) -> None:
                outer.refused += 1
                self.close_connection = True                                 # the body was not read
                self._send(status, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": message}}, {"Connection": "close", **(extra or {})})

            def _door(self) -> bool:
                here = {f"{h}:{outer.port}" for h in (HOST, "localhost")}
                if outer._http is None:
                    self._refuse(503, "the server was switched off")
                elif (self.headers.get("Host") or "").lower() not in here or len(self.headers.get_all("Host") or []) != 1:
                    self._refuse(403, "this server answers only to its own address")
                elif self.headers.get("Origin") is not None and self.headers["Origin"].lower() not in {f"http://{h}" for h in here}:
                    self._refuse(403, "a page of another site may not call this server")
                elif not hmac.compare_digest((self.headers.get("Authorization") or "").encode("utf-8", "replace"), f"Bearer {outer.keys.key}".encode()):
                    self._refuse(401, "the key is missing or wrong", {"WWW-Authenticate": "Bearer"})
                elif self.path.split("?")[0] != PATH:
                    self._refuse(404, f"the address is {PATH}")
                else:
                    return True
                return False

            def do_POST(self) -> None:
                if not self._door():
                    return
                try:
                    n = int(self.headers.get("Content-Length") or -1)
                except ValueError:
                    n = -1
                if n < 0 or self.headers.get("Transfer-Encoding"):
                    return self._refuse(411, "say how long the message is")
                if n > MAX_BODY:
                    return self._refuse(413, "the message is too long")
                if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                    return self._refuse(415, "send application/json")
                outer.calls += 1
                status, body = outer.protocol.handle(self.headers, self.rfile.read(n))
                try:
                    self._send(status, body)
                except ValueError:                                           # not a finite number somewhere: said, not sent as broken JSON
                    self._send(200, {"jsonrpc": "2.0", "id": (body or {}).get("id"), "error": {"code": -32603, "message": "the answer holds a number that is not finite"}})
                except OSError:
                    self.close_connection = True

            def _other(self) -> None:
                if self._door():
                    self._refuse(405, "POST only", {"Allow": "POST"})
            do_GET = do_DELETE = do_PUT = do_PATCH = do_OPTIONS = do_HEAD = _other
        try:
            self._http = _Server((HOST, self.keys.port), Handler)
        except OSError:
            self._http = _Server((HOST, 0), Handler)                          # the port is taken: another one, which the page then shows
            self.keys.port = self._http.server_port
            self.keys.save()
        self._thread = threading.Thread(target=self._http.serve_forever, kwargs={"poll_interval": 0.1}, name="agent-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        http, self._http = self._http, None
        if http:
            http.shutdown()
            http.server_close()
            http.hang_up()                                                   # an agent that is connected is shut out too, not only a new one
