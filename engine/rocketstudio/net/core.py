"""SET-06 / ADR-003 / ADR-010: the only way out of this computer.

Three locks, all in this module:
  1. the Online data master switch (SET-06): a file `online_data.json` in the user's data folder;
     no file, an unreadable file or anything but `"enabled": true` means OFF (the default);
  2. a grant: `grant_for_button(button_id, settings)` is called only by a "Download ..." button's
     route (api/t10.py; verify_T10 N1 greps every other module) and only for a button listed in
     BUTTONS; the grant names the hosts that button may reach;
  3. every request: the switch is read again (turning it OFF stops a running download at its next
     request), HTTPS only, the host must be one of the grant's, redirects are refused, a response
     is size-limited, requests are spaced (ADR-010: >= 1.0 s), retried at most 3 times with back-off
     and Retry-After honoured, and each one is written to a local log (what was sent and to whom).
A request waits on a worker thread so that a job's cancel ends the wait at once (<= 200 ms).
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

SETTINGS_FILE = "online_data.json"
LOG_FILE = "net_log.jsonl"
MAX_RESPONSE_BYTES = 40_000_000

# Download buttons and what each may reach (ADR-010). Adding one is a decision (ADR + STATUS line).
BUTTONS: dict[str, dict[str, Any]] = {
    "thrustcurve.download": {"source": "thrustcurve", "hosts": ("www.thrustcurve.org",),
                             "label": "Download ThrustCurve database", "adr": "ADR-010"},
    # T23 (ADR-023, ADR-003 amendment 3): one host each; gap_s is the least time between two requests
    "weather.hrrr": {"source": "hrrr", "hosts": ("noaa-hrrr-bdp-pds.s3.amazonaws.com",), "gap_s": 0.25,
                     "label": "Download HRRR forecast", "adr": "ADR-023"},
    "weather.gfs": {"source": "gfs", "hosts": ("noaa-gfs-bdp-pds.s3.amazonaws.com",), "gap_s": 0.25,
                    "label": "Download GFS forecast", "adr": "ADR-023"},
    "weather.era5": {"source": "era5", "hosts": ("storage.googleapis.com",), "gap_s": 0.25,
                     "label": "Download ERA5 reanalysis", "adr": "ADR-023"},
    "weather.sounding": {"source": "sounding", "hosts": ("mesonet.agron.iastate.edu", "iem.weather.im"), "gap_s": 1.0,          # the service's second address (ADR-003 amendment 4)
                         "label": "Download balloon sounding", "adr": "ADR-023"},
    "terrain.dem": {"source": "terrain", "hosts": ("copernicus-dem-30m.s3.amazonaws.com",), "gap_s": 0.25,
                    "label": "Download terrain height", "adr": "ADR-023"},
}


class NetError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 409):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class OnlineSettings:
    """SET-06 master switch, kept beside the user's other data (not in the UI preferences, so no
    other route can turn it on). OFF unless the file says exactly true."""

    def __init__(self, folder: str | Path | None):
        self.folder = Path(folder) if folder else None
        self._lock = threading.Lock()
        self._mem: dict[str, Any] = {"enabled": False}

    @property
    def path(self) -> Path | None:
        return self.folder / SETTINGS_FILE if self.folder else None

    def _read(self) -> dict[str, Any]:
        p = self.path
        if p is None:
            return dict(self._mem)
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def enabled(self) -> bool:
        with self._lock:
            return self._read().get("enabled") is True

    def get(self) -> dict[str, Any]:
        with self._lock:
            d = self._read()
        return {"enabled": d.get("enabled") is True, "changed_utc": d.get("changed_utc")}

    def set_enabled(self, on: bool) -> dict[str, Any]:
        if not isinstance(on, bool):
            raise NetError("BAD_SETTING", "enabled must be true or false", field="enabled", status=400)
        with self._lock:
            d = self._read()
            d.update(enabled=on, changed_utc=utc_now())
            if self.path is None:
                self._mem = d
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")
                os.replace(tmp, self.path)
        return self.get()

    @property
    def log_path(self) -> Path | None:
        return (self.folder / "logs" / LOG_FILE) if self.folder else None


@dataclass
class Grant:
    """Permission for one button's job to reach that button's hosts while the switch stays ON."""
    button: str
    source: str
    hosts: tuple[str, ...]
    settings: OnlineSettings
    issued_utc: str = field(default_factory=utc_now)
    _token: object = field(default=None, repr=False)

    @property
    def origin(self) -> str:
        return f"button:{self.button}"


_ISSUED = object()                      # only grant_for_button makes a valid Grant


def require_online(settings: OnlineSettings) -> None:
    """SET-06: refuses while Online data is off. Nothing else about a request is looked at before this."""
    if not isinstance(settings, OnlineSettings) or not settings.enabled():
        raise NetError("ONLINE_OFF", "Online data is off, so nothing is downloaded",
                       why="Settings > Online data is OFF (the default): the app sends nothing off this computer",
                       fix="turn Online data on in Settings, press the Download button, and turn it off again if you like")


def grant_for_button(button_id: str, settings: OnlineSettings) -> Grant:
    """SET-06: called by a Download button's route handler only (verify_T10 N1)."""
    spec = BUTTONS.get(button_id) if isinstance(button_id, str) else None
    if spec is None:
        raise NetError("UNKNOWN_BUTTON", f"no download button {str(button_id)[:40]!r}", field="button", status=400)
    require_online(settings)
    return Grant(button=button_id, source=spec["source"], hosts=tuple(spec["hosts"]), settings=settings, _token=_ISSUED)


class Client:
    """JSON over HTTPS for one grant. `transport` (rocketstudio.net.transport) does the I/O."""

    def __init__(self, grant: Grant, transport: Any = None, user_agent: str = "", min_gap_s: float = 1.0,
                 timeout_s: float = 30.0, max_attempts: int = 3, backoff_s: tuple[float, ...] = (2.0, 4.0),
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] | None = None):
        if not isinstance(grant, Grant) or grant._token is not _ISSUED:
            raise NetError("NO_GRANT", "network calls need a grant from a Download button", status=403)
        from .transport import default_transport
        self.grant = grant
        self.transport = transport or default_transport()
        self.user_agent = user_agent or default_user_agent()
        self.min_gap_s, self.timeout_s, self.max_attempts, self.backoff_s = min_gap_s, timeout_s, max_attempts, backoff_s
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None
        self.requests: list[dict[str, Any]] = []
        self.bytes_sent = 0
        self.bytes_received = 0

    # ------------------------------------------------------------------ checks
    def _check(self, url: str) -> str:
        if not self.grant.settings.enabled():
            raise NetError("ONLINE_OFF", "Online data was turned off, so the download stopped",
                           fix="turn Online data on and press Download again")
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise NetError("TLS_REQUIRED", f"only https is allowed, not {parts.scheme or 'no scheme'}", status=400)
        host = (parts.hostname or "").lower()
        if host not in self.grant.hosts:
            raise NetError("HOST_NOT_ALLOWED", f"{host or '(none)'} is not a host of the {self.grant.button} button",
                           why="each Download button may reach only the hosts named in its ADR", status=403)
        return host

    def _wait(self, seconds: float, ctx: Any) -> None:
        end = self._clock() + max(0.0, seconds)
        while True:
            if ctx is not None:
                ctx.check_cancelled()
            left = end - self._clock()
            if left <= 0:
                return
            (self._sleep or time.sleep)(min(0.02, left))

    def _log(self, row: dict[str, Any]) -> None:
        self.requests.append(row)
        p = self.grant.settings.log_path
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------------ request
    def post_json(self, url: str, body: dict[str, Any], ctx: Any = None) -> Any:
        data = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": self.user_agent}
        host, status, raw = self._exchange("POST", url, headers, data, ctx, {
            "body_keys": sorted(body), "ids": len(body.get("motorIds") or []) if isinstance(body.get("motorIds"), list) else None,
            "data": body.get("data")})
        if status >= 400:
            raise NetError("DOWNLOAD_FAILED", f"{host} answered HTTP {status}", fix="try again later; nothing was stored", status=502)
        return self._json(host, raw)

    def get(self, url: str, first: int | None = None, last: int | None = None, ctx: Any = None) -> bytes:
        """T23: a file, or its bytes first..last (both included). NOT_FOUND when the server has no such file; a server that ignores the
        range or cuts it short is an error, so half a record never passes for a whole one."""
        headers = {"Accept": "*/*", "Accept-Encoding": "identity", "User-Agent": self.user_agent}
        part = first is not None and last is not None
        if part:
            if not 0 <= first <= last:
                raise NetError("BAD_RANGE", "a download asked for an empty part of a file", status=500)
            if last - first + 1 > MAX_RESPONSE_BYTES:
                raise NetError("RESPONSE_TOO_LARGE", f"the part is larger than {MAX_RESPONSE_BYTES // 1_000_000} MB", status=502)
            headers["Range"] = f"bytes={first}-{last}"
        host, status, raw = self._exchange("GET", url, headers, None, ctx, {"range": [first, last] if part else None, "query": urlsplit(url).query or None})
        if status in (403, 404, 416):              # an object store answers 403 for a missing file when listing is not allowed
            raise NetError("NOT_FOUND", f"{host} has no such file", status=404)
        if status >= 400:
            raise NetError("DOWNLOAD_FAILED", f"{host} answered HTTP {status}", fix="try again later; nothing was stored", status=502)
        if part and (status != 206 or len(raw) > last - first + 1):
            raise NetError("BAD_RESPONSE", f"{host} did not send the part that was asked for", status=502)
        return raw

    def get_json(self, url: str, ctx: Any = None) -> Any:
        return self._json((urlsplit(url).hostname or "").lower(), self.get(url, ctx=ctx))

    @staticmethod
    def _json(host: str, raw: bytes) -> Any:
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise NetError("BAD_RESPONSE", f"{host} sent something that is not JSON", status=502) from None

    def _exchange(self, method: str, url: str, headers: dict, data: bytes | None, ctx: Any, note: dict[str, Any]) -> tuple[str, int, bytes]:
        """One request with every lock, the spacing, the retries and the log row; (host, status, body)."""
        host = self._check(url)
        attempt = 0
        while True:
            attempt += 1
            if self._last is not None:
                self._wait(self.min_gap_s - (self._clock() - self._last), ctx)
            self._check(url)                           # the switch again, just before sending
            t0 = self._clock()
            gap = None if self._last is None else t0 - self._last
            self._last = t0
            status, rh, raw, final, err = self._send(method, url, headers, data, ctx)
            ms = (self._clock() - t0) * 1000.0
            self.bytes_sent += len(data or b"")
            self.bytes_received += len(raw or b"")
            self._log({"utc": utc_now(), "origin": self.grant.origin, "method": method, "host": host, "path": urlsplit(url).path,
                       "bytes_sent": len(data or b""), "bytes_received": len(raw or b""), "status": status, "ms": round(ms, 1),
                       "attempt": attempt, "gap_s": None if gap is None else round(gap, 3), **note, "error": err})
            if err is None and final and (urlsplit(final).hostname or "").lower() != host:
                raise NetError("REDIRECT_REFUSED", f"the server redirected to {urlsplit(final).hostname}", status=502)
            retry = err is not None or status in (429, 500, 502, 503, 504)
            if not retry:
                return host, status, raw
            if attempt >= self.max_attempts:
                raise NetError("DOWNLOAD_FAILED", f"{host} did not answer after {attempt} attempts ({err or f'HTTP {status}'})",
                               fix="try again later; nothing was stored", status=502)
            wait = self.backoff_s[min(attempt - 1, len(self.backoff_s) - 1)]
            ra = (rh or {}).get("retry-after")
            if ra is not None:
                try:
                    wait = max(wait, min(float(ra), 120.0))
                except ValueError:
                    pass
            self._wait(wait, ctx)

    def _send(self, method: str, url: str, headers: dict, data: bytes | None, ctx: Any):
        """Run the transport on a worker thread; a cancel ends the wait at once (the thread is left to
        finish on its own and its answer is dropped)."""
        box: dict[str, Any] = {}
        done = threading.Event()

        def work() -> None:
            try:
                box["r"] = self.transport.request(method, url, headers, data, self.timeout_s, MAX_RESPONSE_BYTES)
            except NetError as exc:
                box["e"] = exc
            except Exception as exc:  # noqa: BLE001 - every transport failure is a retryable error
                box["x"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            finally:
                done.set()

        th = threading.Thread(target=work, name="net-request", daemon=True)
        th.start()
        while not done.wait(0.02):
            if ctx is not None:
                ctx.check_cancelled()
        if "e" in box:
            raise box["e"]
        if "x" in box:
            return None, {}, b"", None, box["x"]
        status, rh, raw, final = box["r"]
        return status, {str(k).lower(): v for k, v in (rh or {}).items()}, raw, final, None


def default_user_agent(what: str = "motor") -> str:
    try:
        from ..core.appinfo import app_ref
        a = app_ref()
        return f"{a['name']}/{a['version']} (offline desktop app; {what} download on request)"
    except Exception:  # noqa: BLE001
        return f"rocketstudio/0 (offline desktop app; {what} download on request)"


def read_log(settings: OnlineSettings, since_utc: str | None = None) -> dict[str, Any]:
    """Summary of the local request log (Settings > Online data; the T10 captures)."""
    p = settings.log_path
    rows = []
    try:
        text = p.read_text(encoding="utf-8", errors="replace") if p is not None and p.is_file() else ""
    except OSError:                      # being written by a running download: read it on the next poll
        text = ""
    if text:
        for ln in text.splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if since_utc is None or str(r.get("utc", "")) >= since_utc:
                rows.append(r)
    return {"requests": len(rows), "hosts": sorted({str(r.get("host")) for r in rows}),
            "bytes_sent": sum(int(r.get("bytes_sent") or 0) for r in rows),
            "bytes_received": sum(int(r.get("bytes_received") or 0) for r in rows),
            "last_utc": rows[-1]["utc"] if rows else None}
