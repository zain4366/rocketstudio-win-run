"""The I/O under rocketstudio.net.Client (ADR-010). The only file of the app that opens a connection
off this computer.

  UrllibTransport   HTTPS with the system's certificate store (ssl.create_default_context), no
                    redirects followed (a 3xx is refused), response size limited
  FixtureTransport  development and tests only: answers from rocketstudio.net.fixture (generated
                    motors in the API's shape, not ThrustCurve data); refused in the installed app
                    (frozen), selected with ROCKETSTUDIO_NET_FIXTURE=<seed or "1">
"""

from __future__ import annotations

import os
import ssl
import sys
import urllib.error
import urllib.request
from typing import Any

from .core import NetError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib hook
        raise NetError("REDIRECT_REFUSED", f"the server redirected to {str(newurl)[:80]}; redirects are not followed",
                       why="a Download button may reach only the hosts named in its ADR", status=502)


class UrllibTransport:
    name = "https"

    def __init__(self) -> None:
        ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect())

    def request(self, method: str, url: str, headers: dict, data: bytes, timeout: float, max_bytes: int):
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
