"""The I/O under rocketstudio.net.Client (ADR-010). The only file of the app that opens a connection
off this computer.

  UrllibTransport   HTTPS with the system's certificate store (ssl.create_default_context), no
                    redirects followed (a 3xx is refused), response size limited. A GET (T23) keeps one
                    connection open between requests: a weather profile is many small parts of one file, and
                    the sounding service cuts its answer short when a request says "Connection: close", which
                    urllib always does (seen 2026-12-23)
  FixtureTransport  development and tests only: answers from rocketstudio.net.fixture (generated
                    motors in the API's shape, not ThrustCurve data); refused in the installed app
                    (frozen), selected with ROCKETSTUDIO_NET_FIXTURE=<seed or "1">
"""

from __future__ import annotations

import http.client
import os
import ssl
import sys
import threading
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from .core import NetError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib hook
        raise NetError("REDIRECT_REFUSED", f"the server redirected to {str(newurl)[:80]}; redirects are not followed",
                       why="a Download button may reach only the hosts named in its ADR", status=502)


class UrllibTransport:
    name = "https"

    def __init__(self) -> None:
        self._ctx = ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect())
        self._lock = threading.Lock()
        self._open: tuple[str, http.client.HTTPSConnection] | None = None      # the idle connection of the last GET

    def request(self, method: str, url: str, headers: dict, data: bytes | None, timeout: float, max_bytes: int):
        if method == "GET" and not _proxy(urlsplit(url).hostname or ""):
            return self._get(url, headers, timeout, max_bytes)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self._opener.open(req, timeout=timeout) as r:
                raw = r.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise NetError("RESPONSE_TOO_LARGE", f"the answer is larger than {max_bytes // 1_000_000} MB", status=502)
                return r.status, dict(r.headers.items()), raw, r.geturl()
        except urllib.error.HTTPError as exc:
            raw = exc.read(65536) if hasattr(exc, "read") else b""
            return exc.code, dict(exc.headers.items()) if exc.headers else {}, raw, url


    def _get(self, url: str, headers: dict, timeout: float, max_bytes: int):
        u = urlsplit(url)
        if u.scheme != "https" or not u.hostname:
            raise NetError("TLS_REQUIRED", "only https is allowed", status=400)
        host = f"{u.hostname}:{u.port or 443}"
        with self._lock:                                     # taken out while in use: a cancelled request's thread may still hold it
            idle, self._open = self._open, None
        conn = idle[1] if idle and idle[0] == host else None
        if idle and conn is None:
            idle[1].close()
        target = (u.path or "/") + (f"?{u.query}" if u.query else "")
        for fresh in ((False, True) if conn else (True,)):
            if fresh:
                conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=timeout, context=self._ctx)
            try:
                conn.request("GET", target, headers=headers)
                r = conn.getresponse()
                break
            except (OSError, http.client.HTTPException):
                conn.close()
                if fresh:                                    # an idle connection the server has closed is opened again once
                    raise
        ok = False
        try:
            if r.status in (301, 302, 303, 307, 308):
                raise NetError("REDIRECT_REFUSED", f"the server redirected to {str(r.headers.get('Location'))[:80]}; redirects are not followed",
                               why="a Download button may reach only the hosts named in its ADR", status=502)
            raw = r.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise NetError("RESPONSE_TOO_LARGE", f"the answer is larger than {max_bytes // 1_000_000} MB", status=502)
            want = r.headers.get("Content-Length")
            if want is not None and want.isdigit() and int(want) != len(raw):
                raise ConnectionError(f"{len(raw)} of {want} bytes arrived")          # retried by the client
            ok = not r.will_close and r.isclosed()
            return r.status, dict(r.headers.items()), raw, url
        finally:
            if ok:
                with self._lock:
                    old, self._open = self._open, (host, conn)
                if old:
                    old[1].close()
            else:
                conn.close()


def _proxy(host: str) -> bool:
    """A system proxy for https: urllib knows how to use it, http.client does not."""
    return bool(urllib.request.getproxies().get("https")) and not urllib.request.proxy_bypass(host)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def default_transport() -> Any:
    fx = os.environ.get("ROCKETSTUDIO_NET_FIXTURE")
    if fx:
        if is_frozen():
            raise NetError("FIXTURE_REFUSED", "the fixture transport is for development only", status=500)
        from .fixture import FixtureTransport
        return FixtureTransport.from_env(fx)
    return UrllibTransport()
