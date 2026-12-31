"""Sidecar HTTP server (PLAN 9 Sidecar API; ADR-003 rule 3; ADR-007). Standard library only.

Binds 127.0.0.1 on a random port and serves the UI and the JSON API to the shell's webview.
Every request needs the per-launch token, which the shell generates and passes in the
environment (ROCKETSTUDIO_TOKEN). The webview opens /auth?token=..., which sets an HttpOnly,
SameSite=Strict cookie and redirects to /; API calls then carry the cookie. Requests whose Host
header is not 127.0.0.1:<port> or localhost:<port> are refused (DNS-rebinding defence). Every
response carries a Content-Security-Policy that allows only this origin (no CDNs, ADR-003).

Routes (T2, T6)
  GET  /auth?token=           session cookie, 303 to /
  GET  /                      UI (index.html)
  GET  /static/<file>         UI files
  GET  /v1/status             app, engines (state, ready times), self-test flag
  POST /v1/thermo/rocket      rocket point (SI): propellants, of, pc, eps|pe, model, ambient_p
  POST /v1/flight/calisto_example   RocketPy example flight
  POST /v1/telemetry/mark     {name, epoch_ms}: UI timing marks (shell_visible)
  POST /v1/selftest/report    writes the self-test report (ROCKETSTUDIO_SELFTEST=<path>)
  POST /v1/tour/report        writes the offline-tour report (ROCKETSTUDIO_TOUR=<path>, T6)
  -- T6: jobs (T5 job system; PLAN 9) ---------------------------------------------------------
  POST /v1/jobs {kind, params}      202 {job_id}; kinds: demo.steps, project.solve
  GET  /v1/jobs, /v1/jobs/<id>, /v1/jobs/<id>/events?since=     list, one job, polling fallback
  DELETE /v1/jobs/<id>              cancel (409 JOB_FINISHED when it already ended)
  GET  /v1/ws?since=<seq>           WebSocket: job events in order (ws.py)
  -- T6: project (session.py; T5 io.project_file + core.state) -----------------------------
  GET  /v1/project/status, /v1/project/document, /v1/project/module/<id>
  POST /v1/project/new|open|demo|save|inputs|settings|undo|redo
  POST /v1/project/solve {module}   202 {job_id} (job project.solve); module "all": everything that needs it (T25)
  -- T6: UI support (ui_routes.py) ---------------------------------------------------------
  GET  /v1/units/table; POST /v1/units/format, /v1/units/parse   (T5 rocketstudio.units)
  GET/PUT /v1/prefs; GET /v1/credibility/methods; POST /v1/export/save
  GET  /v1/diagnostics, /v1/diagnostics/crashes; POST /v1/diagnostics/crash   (QA-03)
  -- T12: Aerodynamics page (t12.py): GET /v1/aero/state; POST /v1/aero/analyze, /v1/aero/sweep, /v1/aero/source
  -- T13: Rocket Designer (t13.py): GET /v1/design/state; POST /v1/design/new, edit, live, scene, palette, copy,
     import, motor, materials, presets, fin_import
  -- T14: Structures & Recovery, Settings > Safety checks (t14.py): GET /v1/recovery/state, /v1/safety/limits; POST
     /v1/recovery/solve, inputs, environment, size, deploy; /v1/safety/limits
  -- T15: Flight page, Settings > Launch site defaults (t15.py): GET /v1/flight/state, site_default; POST /v1/flight/solve,
     inputs, environment, atmosphere, series, expression, site_default
  -- T16: Monte Carlo page (t16.py): GET /v1/mc/state, live, pool; POST /v1/mc/inputs, field, run, runs, pool; job kind mc.run
  -- T17: Reports, Fly Day, Design diff, Help, Show calculation, Simple mode (t17.py, t17_simple.py): /v1/reports/*, /v1/flycard/*,
     /v1/cert/*, /v1/diff, /v1/help/*, /v1/simple/state
     (the runs on a warm pool of flight engine workers)
  -- T18: examples, recent projects, validation page, tutorials, About licences, walkthrough recorder (t18.py): /v1/examples[/open|/values],
     /v1/recent[/open], /v1/help/validation, /v1/help/tutorials, /v1/help/licences, /v1/walkthrough/report
  -- T20: Test Data module and hybrid pages (t20.py): /v1/testdata/*, GET /v1/hybrid/drawings, POST /v1/hybrid/export, apply-proposal
  -- T22: aero tables, high angle, roll and wind (t22.py): POST /v1/aero/import, /v1/aero/import/clear, /v1/aero/high-alpha,
         /v1/aero/roll-wind; structures: GET /v1/structures/state; POST /v1/structures/inputs, /solve, /instant
  -- T21: Monte Carlo advanced and the erosion fit (t21.py): GET /v1/mc/advanced; POST /v1/mc/correlation/check,
     /v1/testdata/erosion, /v1/testdata/apply-erosion
  -- T19: hybrid motor engine (t19.py): GET /v1/hybrid/defaults, laws, review; POST /v1/hybrid/law_curve, law_check, injector, n2o,
     inputs (solving: POST /v1/project/solve {module: "hybrid"})
  -- T26: liquid engine (t26.py): GET /v1/liquid/options, defaults, view; POST /v1/liquid/inputs, evaluate, contour, heat, cycles, stability
     (solving: POST /v1/project/solve {module: "liquid"})
  -- T27: Liquid Engine page and the nozzle as a solid (t27.py): GET /v1/liquid/page; POST /v1/liquid/point, targets, compare, dead-time, /v1/nozzle/scene
  -- T28: Flowfield Studio (t28.py): GET /v1/cfd/page, field; POST /v1/cfd/create, estimate, case, finish, probe, line, streamlines, vtk, picture, rate
  -- T29: port flow, flow round the body, Mach sweeps (t29.py): POST /v1/cfd/next, send, table
     (without a graphics card: POST /v1/project/solve {module: "cfd"})
  -- T31: Explorer, launch replay, video, frames of a sudden start (t31.py, t31_video.py, t31_frames.py): /v1/explorer/*, /v1/flight/replay[/attitude], /v1/video/*, /v1/cfd/frames[/*]
  -- T10: Motor Library and Online data (t10.py): /v1/motors/*, /v1/online/*, job kinds motors.import,
     motors.reindex; thrustcurve.download only from POST /v1/online/download (the Download button)
  -- T9: Solid Motor and Nozzle pages (t9.py): /v1/solid/*, /v1/nozzle/*, job kinds solid.simulate, solid.size
  -- T7: Propellants page (t7.py) -------------------------------------------------------------
  GET  /v1/propellants/library, /v1/propellants/point; POST /v1/propellants/custom[/remove|/export|/import],
       /v1/propellants/losses; job kind thermo.sweep (PRP-03)
Errors: {code, message, why, fix, field}.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from . import ws as wsmod
from .engines import EngineError, EngineManager, EngineProcess, now_ms
from .session import ProjectSession, SessionError
from .ui_routes import (CrashLog, Prefs, RouteError, credibility_methods, default_export_dir, diagnostics,
                        ALL, export_save, job_demo_steps, make_solve_job, units_format, units_parse, units_table,
                        validate_demo)

log = logging.getLogger("rocketstudio.api.server")

MAX_BODY = 1 << 20
# T17 (UX-DF1, EXP-04; ADR-017 decision 9): the routes that carry a whole saved project (the design diff of a file the user
# picked, its PDF report; T30: the project that "Open project" reads) take a project file's size, whatever its stored Monte Carlo runs; every other route keeps 1 MiB
PROJECT_BODY = 64 << 20
PROJECT_BODY_ROUTES = ("/v1/project/open", "/v1/diff", "/v1/reports/preview", "/v1/reports/export", "/v1/testdata/sniff", "/v1/testdata/import")
DISCARD_LIMIT = 16 << 20
COOKIE = "rs_token"
# T7 (ADR-008 addendum): the field-plot library (Plotly) creates one empty <style> element, which
# it then fills through the CSSOM, and sets style attributes on its SVG nodes. Both are allowed as
# narrowly as CSP can say it: the hash of the empty string for the element, and inline style
# *attributes*. Inline <style> blocks with content, every script source and every remote origin
# stay blocked exactly as before.
EMPTY_STYLE_HASH = "'sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU='"
CSP = (f"default-src 'self'; script-src 'self'; style-src 'self' {EMPTY_STYLE_HASH}; style-src-attr 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'none'")


def csp_for(port: int, path: str) -> str:
    """CSP with the sidecar's own WebSocket origin. The chart benchmark page (static/bench/, a
    development page that the installer does not contain, ADR-008) also allows inline style
    blocks, which the benchmarked libraries inject; everything else stays 'self' only, plus the
    two narrow style allowances above."""
    styles = "'self' 'unsafe-inline'" if path.startswith("/static/bench/") else f"'self' {EMPTY_STYLE_HASH}"
    return (f"default-src 'self'; script-src 'self'; style-src {styles}; style-src-attr 'unsafe-inline'; "
            f"img-src 'self' data:; font-src 'self'; connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".wgsl": "text/plain; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
         ".woff2": "font/woff2", ".json": "application/json; charset=utf-8"}


def json_safe(x: Any) -> Any:
    """Browsers' JSON.parse rejects NaN and Infinity: send null instead."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    return x


class BadRequest(Exception):
    def __init__(self, code: str, message: str, field: str = "", status: int = 400):
        super().__init__(message)
        self.code, self.message, self.field, self.status = code, message, field, status


def _number(args: dict, key: str, required: bool = True) -> None:
    v = args.get(key)
    if v is None and not required:
        return
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise BadRequest("BAD_NUMBER", f"{key} must be a finite number in SI units", field=key)


def validate_rocket(args: dict) -> dict:
    if not isinstance(args.get("propellants"), dict):
        raise BadRequest("BAD_PROPELLANTS", "propellants must be {fuel: [...], oxidizer: [...]}",
                         field="propellants")
    for k in ("of", "pc"):
        _number(args, k)
    _number(args, "eps", required=False)
    _number(args, "pe", required=False)
    _number(args, "ambient_p", required=False)
    if args.get("eps") is None and args.get("pe") is None:
        raise BadRequest("NO_EXIT_CONDITION", "give eps (area ratio) or pe (exit pressure, Pa)",
                         field="eps")
    return args


def validate_none(args: dict) -> dict:
    return args


ENGINE_ROUTES: dict[str, tuple[str, str, Callable[[dict], dict], float]] = {
    "/v1/thermo/rocket": ("thermo", "rocket", validate_rocket, 60.0),
    "/v1/flight/calisto_example": ("flight", "calisto_example", validate_none, 300.0),
}
GET_ROUTES = {"/", "/index.html", "/v1/status"}
POST_ROUTES = {"/v1/telemetry/mark", "/v1/selftest/report", "/v1/tour/report", *ENGINE_ROUTES}
JOB_RE = re.compile(r"^/v1/jobs/([0-9a-f]{32})(/events)?$")
MODULE_RE = re.compile(r"^/v1/project/module/([a-z_]+)$")
NOT_T6 = object()
PROJECT_POST = {"new", "open", "demo", "save", "inputs", "settings", "undo", "redo", "solve"}
ENGINE_STATUS = {"ENGINE_UNAVAILABLE": 503, "ENGINE_CRASHED": 502, "ENGINE_TIMEOUT": 504,
                 "UNKNOWN_ENGINE": 404}


class Sidecar:
    """State shared by the request handlers."""

    def __init__(self, token: str, engines: Any, ui_dir: str | Path, app_info: dict,
                 selftest_path: str | Path | None = None, log_dir: str | Path | None = None,
                 started_ms: float | None = None, extra: dict | None = None,
                 user_dir: str | Path | None = None, export_dir: str | Path | None = None,
                 tour_path: str | Path | None = None):
        from ..core.jobs import JobManager
        self.token = token
        self.engines = engines
        self.ui_dir = Path(ui_dir).resolve()
        self.app_info = dict(app_info)
        self.selftest_path = Path(selftest_path) if selftest_path else None
        # T6 offline tour (ROCKETSTUDIO_TOUR=<json>): the UI drives itself through every page for the
        # offline capture, without a remote-debugging port (verify_T6 O1)
        self.tour_path = Path(tour_path) if tour_path else None
        self.shell_visible = threading.Event()
        self.log_dir = Path(log_dir) if log_dir else None
        self.started_ms = started_ms or now_ms()
        self.extra = dict(extra or {})
        self.marks: dict[str, float] = {}
        self._lock = threading.Lock()
        self.user_dir = Path(user_dir) if user_dir else None
        self.export_dir = Path(export_dir) if export_dir else default_export_dir(self.user_dir)
        self.jobs = JobManager(max_workers=2)
        self.hub = wsmod.Hub(self.jobs)
        self.session = ProjectSession()
        self.prefs = Prefs(self.user_dir)
        self.crash = CrashLog(self.log_dir)
        from . import t7
        self.sweep_pool = t7.SweepPool(self)
        self.job_kinds: dict[str, tuple[Callable[[dict], dict], Callable]] = {
            "demo.steps": (validate_demo, job_demo_steps),
            "project.solve": (self._validate_solve, make_solve_job(self)),
            "thermo.sweep": (t7.validate_sweep(self), t7.make_sweep_job(self)),      # T7, PRP-03
        }
        from . import t9
        self.job_kinds.update(t9.job_kinds(self))                                    # T9: solid.simulate, solid.size
        from . import t10
        self.job_kinds.update(t10.job_kinds(self))                                   # T10: motors.import, motors.reindex
        from . import t16
        self.mc_pool = None                                                          # T16: the warm worker pool (t16.McPool)
        self.mc_live = None
        self.job_kinds.update(t16.job_kinds(self))                                   # T16: mc.run
        from . import t23
        self.job_kinds.update(t23.job_kinds(self))                                   # T23: flight.simulations, flight.avionics
        from . import t24
        self.job_kinds.update(t24.job_kinds(self))                                   # T24: design.vehicle
        from . import t23a
        self.job_kinds.update(t23a.job_kinds(self))                                  # T23a: flier.finder, flier.calibrate, flier.field_day
        from . import t30
        self.opt_worker = self.opt_live = self.opt_applied = None                    # T30: the optimiser's own engine process (t30.OptWorker)
        self.job_kinds.update(t30.job_kinds(self))                                   # T30: opt.run
        from . import t31
        self.job_kinds.update(t31.job_kinds(self))                                   # T31: explorer.rerun
        from . import t30a
        self.bench_worker = self.bench_live = self.bench_last = None                 # T30a: the flight computer bench's own engine process and its last test
        self.job_kinds.update(t30a.job_kinds(self))                                  # T30a: bench.run
        from ..core.autosave import Autosave
        self.autosave = Autosave(self.session, self.user_dir)                        # T25 (SH-08): serve() starts it
        self.agent = None                                                            # T25 (API-04): the agent server while it is switched on (api/t25.py)

    def _validate_solve(self, params: dict) -> dict:
        module = params.get("module")
        if module != ALL:                                                            # T25: everything that needs it
            self.session.check_solvable(module)
        return {"module": module, "use_cache": bool(params.get("use_cache", True)),
                "force": bool(params.get("force", False))}

    def submit_job(self, kind: Any, params: Any) -> str:
        if not isinstance(kind, str) or kind not in self.job_kinds:
            raise BadRequest("UNKNOWN_JOB_KIND", f"unknown job kind {kind!r}", field="kind")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise BadRequest("BAD_PARAMS", "params must be an object", field="params")
        validate, fn = self.job_kinds[kind]
        return self.jobs.submit(kind, fn, **validate(params))

    def shutdown(self) -> None:
        self.hub.close()
        self.jobs.shutdown(wait=False)
        self.sweep_pool.stop()
        from . import t16
        t16.stop(self)
        from . import t30
        t30.stop(self)
        from . import t30a
        t30a.stop(self)
        if self.agent is not None:                                                   # T25
            self.agent.stop()
        self.autosave.close()

    def token_ok(self, candidate: str | None) -> bool:
        return bool(candidate) and hmac.compare_digest(candidate.encode(), self.token.encode())

    def sidecar_info(self) -> dict:
        return {"pid": os.getpid(), "started_ms": self.started_ms, "frozen": bool(getattr(sys, "frozen", False)),
                "executable": sys.executable, **self.extra}

    def status(self) -> dict:
        return {"app": self.app_info, "engines": self.engines.status(),
                "selftest": self.selftest_path is not None, "tour": self.tour_path is not None,
                # T10: the download stage's tour (ROCKETSTUDIO_TOUR_KIND=download) presses the Download button
                "tour_kind": (os.environ.get("ROCKETSTUDIO_TOUR_KIND") or "pages") if self.tour_path is not None else None,
                # T18: the keyboard-walkthrough recorder runs when the app was started with ROCKETSTUDIO_WALKTHROUGH (owner's script)
                "walkthrough": bool(os.environ.get("ROCKETSTUDIO_WALKTHROUGH")),
                "sidecar": self.sidecar_info(),
                "autosave": self.autosave.status(),                                    # T25 (SH-08): for the status bar, without a poll of its own
                "marks": dict(self.marks)}

    def mark(self, name: str, epoch_ms: float) -> None:
        with self._lock:
            self.marks.setdefault(name, float(epoch_ms))
        if name == "shell_visible":
            self.shell_visible.set()

    def write_tour(self, body: dict) -> Path:
        if self.tour_path is None:
            raise BadRequest("NO_TOUR", "tour reporting is off for this launch", status=409)
        app = {k: v for k, v in self.app_info.items() if k != "name"}
        rep = {"written_ms": now_ms(), "app": app, "sidecar": self.sidecar_info(), "tour": body}
        self.tour_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.tour_path.with_name(self.tour_path.name + ".tmp")
        tmp.write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, self.tour_path)
        return self.tour_path

    def write_report(self, body: dict) -> Path:
        if self.selftest_path is None:
            raise BadRequest("NO_SELFTEST", "self-test reporting is off for this launch", status=409)
        # The product name stays out of result files (verify_T0 C4: only constants.json holds it)
        app = {k: v for k, v in self.app_info.items() if k != "name"}
        rep = {"written_ms": now_ms(), "app": app, "sidecar": self.sidecar_info(),
               "marks": dict(self.marks), "engines": self.engines.status()}
        for k in ("ui_results", "ui_timing", "cea_reference", "ui_errors"):
            if k in body:
                rep[k] = body[k]
        self.selftest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.selftest_path.with_name(self.selftest_path.name + ".tmp")
        tmp.write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, self.selftest_path)
        return self.selftest_path


class Handler(BaseHTTPRequestHandler):
    server_version = "rocketstudio-sidecar"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    @property
    def sc(self) -> Sidecar:
        return self.server.sidecar  # type: ignore[attr-defined]

    def setup(self):
        super().setup()
        try:   # no Nagle delay on the loopback connection (small JSON and file responses)
            import socket
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def log_message(self, fmt, *args):  # noqa: D401 - route access log to logging
        log.debug("%s %s", self.address_string(), fmt % args)

    # ------------------------------------------------------------ responses
    def _send(self, status: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp_for(self.server.server_port, urlsplit(self.path).path))  # type: ignore[attr-defined]
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        # Headers and body in one write: two small writes on a keep-alive connection meet Nagle's
        # algorithm and the client's delayed ACK and stall about 40 ms per response (T6: the UI's
        # 30 start-up files took ~1 s on the laptop, verify_T2 K1)
        self._headers_buffer.append(b"\r\n")
        payload = b"".join(self._headers_buffer) + (body if self.command != "HEAD" else b"")
        self._headers_buffer = []
        self.wfile.write(payload)

    def _json(self, status: int, obj: Any) -> None:
        self._send(status, json.dumps(json_safe(obj)).encode("utf-8"), TYPES[".json"])

    def _err(self, status: int, code: str, message: str, why: str = "", fix: str = "",
             field: str = "") -> None:
        self._json(status, {"code": code, "message": message, "why": why, "fix": fix, "field": field})

    # ------------------------------------------------------------ checks
    def _host_ok(self) -> bool:
        port = self.server.server_port  # type: ignore[attr-defined]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _authed(self) -> bool:
        if self.sc.token_ok(self.headers.get("X-RS-Token")):
            return True
        raw = self.headers.get("Cookie")
        if raw:
            try:
                c = SimpleCookie(raw)
            except Exception:  # noqa: BLE001
                return False
            if COOKIE in c and self.sc.token_ok(c[COOKIE].value):
                return True
        return False

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise BadRequest("BAD_LENGTH", "Content-Length is not a number") from None
        limit = PROJECT_BODY if urlsplit(self.path).path in PROJECT_BODY_ROUTES else MAX_BODY
        if n > limit:
            self.close_connection = True
            if n <= DISCARD_LIMIT:
                left = n
                while left > 0:
                    chunk = self.rfile.read(min(65536, left))
                    if not chunk:
                        break
                    left -= len(chunk)
            raise BadRequest("BODY_TOO_LARGE", f"request body over {limit} bytes", status=413)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise BadRequest("BAD_JSON", "request body is not valid JSON") from None
        if not isinstance(obj, dict):
            raise BadRequest("BAD_JSON", "request body must be a JSON object")
        return obj

    # ------------------------------------------------------------ routing
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        try:
            if not self._host_ok():
                return self._err(403, "BAD_HOST", "request refused: unexpected Host header",
                                 why="only 127.0.0.1 and localhost on this port are served")
            url = urlsplit(self.path)
            path = url.path
            if path == "/auth":
                if method != "GET":
                    return self._err(405, "METHOD", "use GET")
                token = (parse_qs(url.query).get("token") or [""])[0]
                if not self.sc.token_ok(token):
                    return self._err(403, "BAD_TOKEN", "wrong session token", fix="restart the app")
                cookie = f"{COOKIE}={self.sc.token}; HttpOnly; SameSite=Strict; Path=/"
                return self._send(303, b"", "text/plain", {"Location": "/", "Set-Cookie": cookie})
            if not self._authed():
                return self._err(401, "NO_TOKEN", "missing or wrong session token",
                                 why="every request needs this launch's token",
                                 fix="restart the app")
            if path.startswith("/static/"):
                if method != "GET":
                    return self._err(405, "METHOD", "use GET")
                return self._static(path[len("/static/"):])
            if self._t6(method, path, url.query) is not NOT_T6:
                return None
            if path in GET_ROUTES and method == "GET":
                if path in ("/", "/index.html"):
                    return self._static("index.html")
                return self._json(200, self.sc.status())
            if path in POST_ROUTES and method == "POST":
                body = self._body()
                if path == "/v1/telemetry/mark":
                    name, ms = body.get("name"), body.get("epoch_ms")
                    if not isinstance(name, str) or not isinstance(ms, (int, float)):
                        raise BadRequest("BAD_MARK", "mark needs name (text) and epoch_ms (number)")
                    self.sc.mark(name, float(ms))
                    return self._json(200, {"ok": True})
                if path == "/v1/selftest/report":
                    p = self.sc.write_report(body)
                    return self._json(200, {"ok": True, "path": str(p)})
                if path == "/v1/tour/report":
                    p = self.sc.write_tour(body)
                    return self._json(200, {"ok": True, "path": str(p)})
                engine, op, validate, timeout = ENGINE_ROUTES[path]
                args = validate(body)
                t = time.perf_counter()
                try:
                    result = self.sc.engines.request(engine, op, args, timeout=timeout)
                except EngineError as exc:
                    return self._json(ENGINE_STATUS.get(exc.code, 422), exc.as_dict())
                if isinstance(result, dict):
                    result = dict(result, request_s=time.perf_counter() - t)
                return self._json(200, result)
            if path in GET_ROUTES or path in POST_ROUTES:
                return self._err(405, "METHOD", f"{method} not allowed on {path}")
            return self._err(404, "NOT_FOUND", f"no route {path}")
        except BadRequest as exc:
            return self._err(exc.status, exc.code, exc.message, field=exc.field)
        except (SessionError, RouteError) as exc:
            return self._json(exc.status, exc.as_dict())
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception as exc:  # noqa: BLE001 - never kill the server thread
            log.exception("internal error on %s %s", method, self.path)
            return self._err(500, "INTERNAL", "internal sidecar error", why=type(exc).__name__,
                             fix="see sidecar.log")

    # ------------------------------------------------------------ T6 routes
    def _t6(self, method: str, path: str, query: str):
        """Answers a T6 route; returns NOT_T6 (and sends nothing) when the path is not one."""
        sc = self.sc
        q = parse_qs(query)
        if path == "/v1/ws":
            if method != "GET":
                return self._err(405, "METHOD", "use GET")
            return self._websocket(q)
        if path == "/v1/jobs":
            if method == "GET":
                return self._json(200, {"jobs": sc.jobs.list()})
            if method == "POST":
                body = self._body()
                jid = sc.submit_job(body.get("kind"), body.get("params"))
                return self._json(202, {"job_id": jid, "kind": body.get("kind")})
            return self._err(405, "METHOD", f"{method} not allowed on {path}")
        m = JOB_RE.match(path)
        if m:
            from ..core.jobs import JobError
            jid, events = m.group(1), m.group(2)
            try:
                if method == "GET" and events:
                    since = int((q.get("since") or ["0"])[0] or 0)
                    return self._json(200, {"events": sc.jobs.events(jid, since)})
                if method == "GET":
                    return self._json(200, sc.jobs.get(jid).as_dict())
                if method == "DELETE" and not events:
                    if sc.jobs.cancel(jid):
                        return self._json(200, {"job_id": jid, "cancelled": True})
                    return self._err(409, "JOB_FINISHED", "the job has already finished",
                                     fix="nothing to cancel")
            except JobError as exc:
                return self._json(404, exc.as_dict())
            except ValueError:
                raise BadRequest("BAD_SINCE", "since must be an integer", field="since") from None
            return self._err(405, "METHOD", f"{method} not allowed on {path}")
        if path.startswith("/v1/project/"):
            name = path[len("/v1/project/"):]
            mm = MODULE_RE.match(path)
            if method == "GET":
                if name == "status":
                    return self._json(200, sc.session.status())
                if name == "document":
                    return self._json(200, {"text": sc.session.document()})
                if mm:
                    return self._json(200, sc.session.module(mm.group(1)))
                return self._err(404, "NOT_FOUND", f"no route {path}")
            if method != "POST" or name not in PROJECT_POST:
                return self._err(405 if name in PROJECT_POST else 404, "METHOD" if name in PROJECT_POST
                                 else "NOT_FOUND", f"{method} {path} is not a route")
            body = self._body()
            s = sc.session
            if name == "new":
                st = s.new(str(body.get("name") or "Untitled"))
                from ..core import settings_file
                mods, rep = settings_file.new_project_parts(sc.prefs.get())             # T25: the user's defaults (SET-03, SET-04, SET-08)
                return self._json(200, s.start_with(mods, rep) if mods or rep else st)
            if name == "open":
                if isinstance(body.get("path"), str) and body["path"]:
                    st = s.open_path(body["path"])
                    from . import t18
                    t18.remember(sc, st.get("path") or body["path"], st.get("name"))     # T18: recent projects (HOME-02)
                    return self._json(200, st)
                if isinstance(body.get("text"), str):
                    return self._json(200, s.open_text(body["text"], str(body.get("filename") or "")))
                raise BadRequest("NO_FILE", "give path or text", field="path")
            if name == "demo":
                return self._json(200, s.demo())
            if name == "save":
                p = body.get("path")
                st = s.save(p if isinstance(p, str) and p else None)
                from . import t18
                t18.remember(sc, st.get("path"), st.get("name"))                       # T18: recent projects (HOME-02)
                return self._json(200, st)
            if name == "inputs":
                return self._json(200, s.set_inputs(body.get("module"), body.get("set"), body.get("inputs")))
            if name == "settings":
                return self._json(200, s.set_settings(body.get("mode")))
            if name == "undo":
                return self._json(200, s.undo())
            if name == "redo":
                return self._json(200, s.redo())
            if name == "solve":
                jid = sc.submit_job("project.solve", {k: body[k] for k in ("module", "use_cache", "force") if k in body})
                return self._json(202, {"job_id": jid, "kind": "project.solve"})
        if path.startswith("/v1/cfd/"):
            from . import t28                    # T28: Flowfield Studio
            if t28.handle(self, method, path, {k: v[0] for k, v in q.items()}):
                return None
            from . import t29                    # T29: sweeps and the drag table
            if t29.handle(self, method, path):
                return None
        if path.startswith("/v1/propellants/"):
            from . import t7
            t7.handle(self, method, path)
            return None
        if path.startswith(("/v1/liquid/", "/v1/nozzle/")):
            from . import t27                    # T27: the liquid engine's page, the nozzle as a solid
            if t27.handle(self, method, path):
                return None
        if path.startswith(("/v1/solid/", "/v1/nozzle/")):
            from . import t9
            t9.handle(self, method, path)
            return None
        if path in ("/v1/mc/advanced", "/v1/mc/correlation/check", "/v1/testdata/erosion", "/v1/testdata/apply-erosion"):
            from . import t21                    # T21: Monte Carlo advanced, throat erosion fit (MC-04, MC-06, MC-07, MC-09, TST-08)
            t21.handle(self, method, path)
            return None
        if path.startswith("/v1/testdata/") or path in ("/v1/hybrid/drawings", "/v1/hybrid/export", "/v1/hybrid/apply-proposal",
                                                           "/v1/hybrid/tank"):
            from . import t20                    # T20: Test Data module, hybrid drawings, exports and sizing proposal
            t20.handle(self, method, path)
            return None
        if path.startswith("/v1/hybrid/"):
            from . import t19                    # T19: hybrid motor engine
            t19.handle(self, method, path)
            return None
        if path.startswith("/v1/liquid/"):
            from . import t26                    # T26: liquid engine
            t26.handle(self, method, path, q)
            return None
        if path.startswith(("/v1/motors/", "/v1/online/")):
            from . import t10
            t10.handle(self, method, path)
            return None
        if path.startswith(("/v1/aero/import", "/v1/aero/high-alpha", "/v1/aero/roll-wind", "/v1/structures/")):
            from . import t22                    # T22: imported tables, high angle, roll and wind; loads, flutter, heating
            t22.handle(self, method, path)
            return None
        if path.startswith("/v1/aero/"):
            from . import t12
            t12.handle(self, method, path)
            return None
        if path.startswith("/v1/design/"):
            from . import t24                    # T24: 3-D scene, clusters, aids, budgets, parts list, drawings, more file formats
            if t24.handle(self, method, path):
                return None
            from . import t13
            t13.handle(self, method, path)
            return None
        if path.startswith(("/v1/recovery/", "/v1/safety/")):
            from . import t14
            t14.handle(self, method, path)
            return None
        if path.startswith("/v1/flier/"):
            from . import t23a                   # T23a: motor finder, recommended delay, logbook, go/no-go
            t23a.handle(self, method, path)
            return None
        if path.startswith("/v1/flight/"):
            from . import t23                    # T23: downloads into the environment, sites, map file, table, comparison, logs, sensors
            if t23.handle(self, method, path):
                return None
        from . import t31                        # T31: the Explorer, the replay, videos, the frames of a sudden start
        if path.startswith(t31.PREFIXES):
            if t31.handle(self, method, path, q):
                return None
            return self._err(404, "NOT_FOUND", f"no route {path}")
        if path.startswith("/v1/flight/") and path not in ENGINE_ROUTES:
            from . import t15
            t15.handle(self, method, path)
            return None
        if path.startswith("/v1/mc/"):
            from . import t16
            t16.handle(self, method, path, q)
            return None
        if path.startswith("/v1/opt/"):
            from . import t30                    # T30: the design optimiser, the engine optimiser, the local sensitivity table
            t30.handle(self, method, path, q)
            return None
        if path.startswith("/v1/bench/"):
            from . import t30a                   # T30a: the flight computer test bench
            t30a.handle(self, method, path, q)
            return None
        if path.startswith(("/v1/examples", "/v1/recent", "/v1/walkthrough/")) or path in ("/v1/help/validation", "/v1/help/tutorials",
                                                                                         "/v1/help/licences"):
            from . import t18                    # T18: examples, recent projects, validation page, tutorials, licences, walkthrough
            if t18.handle(self, method, path, q):
                return None
            return self._err(404, "NOT_FOUND", f"no route {path}")
        from . import t32                        # T32: the guide of every page, the words behind F1, the tour and the evaluation
        if path in t32.ROUTES:
            t32.handle(self, method, path, q)
            return None
        from . import t25                        # T25: Home, Settings, search, autosave, plugins, the agent server, packs, FMEA, IREC checks
        if path.startswith(t25.PREFIXES):
            t25.handle(self, method, path, q)
            return None
        from . import t24a                       # T24a: the Rocketry Challenge tab, ejection charges and vents
        if path.startswith(t24a.PREFIXES):
            t24a.handle(self, method, path, q)
            return None
        if path.startswith(("/v1/reports/", "/v1/flycard/", "/v1/cert/", "/v1/help/", "/v1/simple/")) or path == "/v1/diff":
            from . import t17                    # T17: Reports, Fly Day, Design diff, Help, Show calculation, Simple mode
            t17.handle(self, method, path, q)
            return None
        if path == "/v1/units/table" and method == "GET":
            return self._json(200, units_table())
        if path == "/v1/units/format" and method == "POST":
            return self._json(200, units_format(self._body()))
        if path == "/v1/units/parse" and method == "POST":
            return self._json(200, units_parse(self._body()))
        if path == "/v1/prefs":
            if method == "GET":
                return self._json(200, sc.prefs.get())
            if method == "PUT":
                return self._json(200, sc.prefs.update(self._body()))
            return self._err(405, "METHOD", "use GET or PUT")
        if path == "/v1/credibility/methods" and method == "GET":
            return self._json(200, credibility_methods())
        if path == "/v1/export/save" and method == "POST":
            return self._json(200, export_save(sc.export_dir, self._body()))
        if path == "/v1/diagnostics" and method == "GET":
            return self._json(200, diagnostics(sc))
        if path == "/v1/diagnostics/crashes" and method == "GET":
            lim = int((q.get("limit") or ["50"])[0] or 50)
            return self._json(200, {"crashes": sc.crash.recent(max(1, min(lim, 200)))})
        if path == "/v1/diagnostics/crash" and method == "POST":
            rec = sc.crash.add(self._body())
            log.error("UI crash: %s", rec.get("message", ""))
            return self._json(200, {"ok": True, "logged_utc": rec["logged_utc"]})
        return NOT_T6

    def _websocket(self, q: dict) -> None:
        port = self.server.server_port  # type: ignore[attr-defined]
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return self._err(403, "BAD_ORIGIN", "WebSocket refused: foreign origin")
        key = self.headers.get("Sec-WebSocket-Key")
        if (self.headers.get("Upgrade", "").lower() != "websocket" or not key
                or self.headers.get("Sec-WebSocket-Version") != "13"):
            return self._err(400, "NOT_WEBSOCKET", "expected a WebSocket upgrade (version 13)")
        try:
            since = int(q["since"][0]) if "since" in q else None
        except ValueError:
            raise BadRequest("BAD_SINCE", "since must be an integer", field="since") from None
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", wsmod.accept_key(key))
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        wsmod.serve(self.connection, self.sc.hub, since)
        return None

    def _static(self, rel: str) -> None:
        rel = unquote(rel)
        parts = rel.split("/")
        if (not rel or "\\" in rel or ":" in rel or "\x00" in rel
                or any(p in ("", ".", "..") for p in parts)):
            return self._err(404, "NOT_FOUND", "no such file")
        p = (self.sc.ui_dir / Path(*parts)).resolve()
        try:
            p.relative_to(self.sc.ui_dir)
        except ValueError:
            return self._err(404, "NOT_FOUND", "no such file")
        if not p.is_file():
            return self._err(404, "NOT_FOUND", "no such file")
        ctype = TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        return self._send(200, p.read_bytes(), ctype)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        # HTTPServer.server_bind calls socket.getfqdn(host), a reverse DNS query for 127.0.0.1
        # (seen in the T2 capture as 1.0.0.127.in-addr.arpa). The name is never used.
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), port


def keep_port(sock: Any) -> None:
    """No other program can listen on the same port (Windows would let it). For a listener on this computer (T25, mcp/server.py)."""
    import socket
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)


def hang_up(sock: Any) -> None:
    """End a connection a program on this computer holds open."""
    import socket
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass                                                                 # it ended by itself


def make_server(sidecar: Sidecar, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    httpd = _Server((host, port), Handler)
    httpd.sidecar = sidecar  # type: ignore[attr-defined]
    return httpd


# ------------------------------------------------------------------------------ main

def build_engines(log_dir: Path, names: tuple[str, ...] = ("thermo", "flight")) -> EngineManager:
    """The engines (T2: thermo, flight), each in a worker process of this same executable."""
    from . import paths
    env = paths.worker_env()
    return EngineManager({
        name: EngineProcess(name, paths.worker_argv(name), env=env, cwd=log_dir,
                            log_path=log_dir / f"engine_{name}.log", ready_timeout=120.0)
        for name in names
    })


def setup_logging(log_dir: Path) -> None:
    logging.basicConfig(filename=str(log_dir / "sidecar.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def serve() -> int:
    t_start = now_ms()
    from . import paths, winproc
    paths.configure_frozen_env()
    log_dir = paths.log_dir()
    setup_logging(log_dir)
    token = os.environ.get("ROCKETSTUDIO_TOKEN") or secrets.token_hex(32)
    consts = paths.constants()
    app_info = {"name": consts["APP_NAME"], "name_status": consts.get("APP_NAME_STATUS", ""),
                "version": consts.get("APP_VERSION", "")}
    parent = int(os.environ.get("ROCKETSTUDIO_PARENT_PID") or 0)
    extra: dict[str, Any] = {"parent_pid": parent or None, "in_job": None,
                             "shell_t0_ms": float(os.environ.get("ROCKETSTUDIO_SHELL_T0_MS") or 0) or None,
                             "log_dir": str(log_dir)}
    from ..core import folders
    from ..core.appinfo import NOW, user_data_dir
    folders.settle()                                                                 # T25 (SET-05): finishes a move of the data folder
    os.environ[NOW] = str(user_data_dir())                                          # the engines use the same folder as long as this run lasts
    engines = build_engines(log_dir)
    sc = Sidecar(token, engines, paths.ui_dir(), app_info,
                 selftest_path=os.environ.get("ROCKETSTUDIO_SELFTEST") or None,
                 log_dir=log_dir, started_ms=t_start, extra=extra, user_dir=user_data_dir(),
                 tour_path=os.environ.get("ROCKETSTUDIO_TOUR") or None)
    from .ui_routes import install_python_hooks
    install_python_hooks(sc.crash)
    httpd = make_server(sc)
    port = httpd.server_port
    if parent:
        winproc.watch_parent(parent)

    def start_engines():
        # Workers inherit the job only if we are already in it: wait for the shell to assign us.
        # (Written to sc.extra, the Sidecar's own copy: T2 session 2 found the report always
        # showing in_job None because this wrote to the dict the Sidecar had copied.)
        sc.extra["in_job"] = winproc.wait_in_job(3.0) if parent else winproc.in_job()
        if parent and sc.extra["in_job"] is False:
            log.error("not inside the shell's Job Object after 3 s; starting engines anyway")
        engines.start_all()

    threading.Thread(target=start_engines, daemon=True, name="engines-start").start()

    def warm_imports():
        # pydantic, the module registry and the unit tables (amendment A2), once the UI has painted
        # (or after 3 s): importing them holds the GIL for most of a second, and doing that while
        # the webview loads the UI's files delayed the first paint (T6 laptop round 2: 2.2 s)
        sc.shell_visible.wait(3.0)
        try:
            sc.session.status()
            units_table()
            from ..aero import module as _aero  # noqa: F401  (T12: the first Aerodynamics request does not import it)
            # T13: the Rocket Designer's first edit must meet the 200 ms live budget (QA-04): its modules are imported
            # and one starter rocket is computed here, off the request path
            from . import t13 as _t13  # noqa: F401
            from ..design import edit as _edit, live as _live, scene as _scene
            _d = _edit.starter()
            _scene.build(_d)
            _live.compute(_d, None)
        except Exception:  # noqa: BLE001
            log.exception("warm-up of the project and unit routes failed")

    threading.Thread(target=warm_imports, daemon=True, name="warm-imports").start()
    sc.autosave.start()                                                              # T25 (SH-08)
    log.info("listening on 127.0.0.1:%d (frozen=%s)", port, paths.is_frozen())
    sys.stdout.write("ROCKETSTUDIO_READY " + json.dumps({"port": port, "pid": os.getpid()}) + "\n")
    sys.stdout.flush()
    if not os.environ.get("ROCKETSTUDIO_TOKEN"):
        sys.stdout.write(f"dev mode: open http://127.0.0.1:{port}/auth?token={token}\n")
        sys.stdout.flush()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        sc.shutdown()
        engines.stop_all()
    return 0
